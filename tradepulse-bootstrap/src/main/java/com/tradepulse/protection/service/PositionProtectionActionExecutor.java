package com.tradepulse.protection.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.service.PaperPositionService;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionAction;
import com.tradepulse.protection.domain.ProtectionEvent;
import com.tradepulse.protection.domain.ProtectionLeg;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionActionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
import com.tradepulse.protection.repo.ProtectionLegRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskLock;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.persistence.EntityManager;
import jakarta.persistence.EntityNotFoundException;
import jakarta.persistence.PersistenceContext;
import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 保护动作处理器（R28/R29）：REST 人工处置与内部自动兜底共用。
 *
 * <p>锁序：{@code bucketGate.lockAll(该任务的 disable/delete 键集)} → {@code tradeTaskLock.lock(task)}
 * → 保护行 FOR UPDATE（与 disable 一致）。交易所在内的只读预检在锁前完成（见
 * {@link PositionProtectionCloseSupport#prepareClosePreflight}），锁内只回放录制事实。
 *
 * <p>动作结果在事务内提交（含 409 拒绝与兜底失败记录），facade 在提交后再决定抛错，
 * 确保每次动作都留下 protection_actions 与 protection_events；C2 可重试冲突不落任何持久化记录。
 *
 * <p>F-77（R30）：可重试码分类（与 Python 执行器一致，Python 连续达阈值后升级 MANUAL_REVIEW）：
 * 冲突型 {@code VENUE_POSITION_MISMATCH / POSITION_CHANGED / BUCKET_CHANGED /
 * UNKNOWN_ORDER_PENDING}；等待型（不计入升级阈值）{@code PARTIAL_CLOSE_IN_FLIGHT /
 * CLOSE_CANCEL_IN_FLIGHT / RESTING_ORDER_PENDING}。
 */
@Service
@RequiredArgsConstructor
public class PositionProtectionActionExecutor {

    private static final Set<String> ALERT_ONLY_STATUSES = Set.of(
            PositionProtection.STATUS_PENDING,
            PositionProtection.STATUS_RETRY_WAIT,
            PositionProtection.STATUS_RETRY_EXHAUSTED,
            PositionProtection.STATUS_MANUAL_REVIEW);
    /** 内部接口返回 retryable=true 且零持久化的冲突码（R29 C2）。 */
    private static final Set<String> RETRYABLE_FALLBACK_CODES = Set.of(
            "PARTIAL_CLOSE_IN_FLIGHT",
            "CLOSE_CANCEL_IN_FLIGHT",
            "RESTING_ORDER_PENDING",
            "UNKNOWN_ORDER_PENDING",
            "VENUE_POSITION_MISMATCH",
            "POSITION_CHANGED",
            "BUCKET_CHANGED");

    private final PositionProtectionRepository protectionRepository;
    private final ProtectionActionRepository actionRepository;
    private final ProtectionEventRepository eventRepository;
    private final ProtectionLegRepository legRepository;
    private final TradeTaskRepository taskRepository;
    private final UserRepository userRepository;
    private final AccountRepository accountRepository;
    private final OrderRepository orderRepository;
    private final OrderSubmitIntentRepository intentRepository;
    private final PaperPositionService paperPositionService;
    private final TradeTaskLock tradeTaskLock;
    private final ExecutionBucketGate bucketGate;
    private final ExecutionBucketKeyResolver bucketKeyResolver;
    private final PositionProtectionCloseSupport closeSupport;
    private final JsonMapper jsonMapper;

    @PersistenceContext
    private EntityManager entityManager;

    @Transactional
    public ActionExecution execute(ActionCommand cmd) {
        long taskId = cmd.taskId();
        long protectionId = cmd.protectionId();
        List<ExecutionBucketGate.BucketKey> gateKeys = resolveGateKeys(taskId);
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();

        TradeTask task = taskRepository.findById(taskId).orElse(null);
        if (task == null) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "TASK_CHANGED")
                    .withMessageZh("交易不存在或已删除，请重试");
        }
        try {
            tradeTaskLock.lock(task);
        } catch (EntityNotFoundException ex) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "TASK_CHANGED")
                    .withMessageZh("交易不存在或已删除，请重试");
        }
        try {
            verifyFreshGateKeys(taskId, gateKeys);
        } catch (ApiException ex) {
            String code = errorCodeOf(ex);
            if ("BUCKET_CHANGED".equals(code)) {
                String status = protectionRepository.findById(protectionId)
                        .map(PositionProtection::getStatus)
                        .orElse(null);
                return retryable(cmd, status, code, ex.getMessageZh());
            }
            throw ex;
        }

        PositionProtection protection = protectionRepository.findByIdForUpdate(protectionId).orElse(null);
        if (protection == null || !Objects.equals(protection.getTradeTaskId(), taskId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "保护不存在")
                    .withMessageZh("保护不存在");
        }
        // 内部接口幂等：锁内重查已 APPLIED 的动作，直接返回其持久化结果，不再建单。
        if (cmd.idempotencyKey() != null) {
            ProtectionAction existing = actionRepository
                    .findByProtectionIdAndActionAndIdempotencyKey(
                            protectionId, cmd.action(), cmd.idempotencyKey())
                    .orElse(null);
            if (existing != null && ProtectionAction.STATUS_APPLIED.equals(existing.getStatus())) {
                return replay(existing, cmd);
            }
        }
        String statusBefore = protection.getStatus();
        return switch (cmd.action()) {
            case ProtectionAction.ACTION_REARM ->
                    applyRearm(task, protection, cmd, statusBefore);
            case ProtectionAction.ACTION_FALLBACK_CLOSE ->
                    applyFallbackClose(task, protection, cmd, statusBefore);
            case ProtectionAction.ACTION_ACCEPT_ALERT_ONLY ->
                    applyAcceptAlertOnly(protection, cmd, statusBefore);
            case ProtectionAction.ACTION_MARK_RESOLVED ->
                    applyMarkResolved(task, protection, cmd, statusBefore);
            default -> throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                    "PROTECTION_ACTION_INVALID: " + cmd.action())
                    .withMessageZh("未知的保护动作：" + cmd.action());
        };
    }

    // ------------------------------------------------------------------
    // actions

    private ActionExecution applyRearm(
            TradeTask task, PositionProtection protection, ActionCommand cmd, String statusBefore) {
        Instant now = Instant.now();
        if (!PositionProtection.REARMABLE_STATUSES.contains(statusBefore)) {
            return reject(protection, cmd, statusBefore, "PROTECTION_STATE_INVALID",
                    "当前状态不允许 REARM：" + statusBefore, now);
        }
        if (closeSupport.positionQuantity(task).signum() == 0) {
            return reject(protection, cmd, statusBefore, "POSITION_EMPTY",
                    "该交易持仓为空，不能重新挂保护", now);
        }
        if (closeSupport.hasInFlightFallback(protection)) {
            return reject(protection, cmd, statusBefore, "FALLBACK_IN_FLIGHT",
                    "兜底平仓仍在途，不能 REARM", now);
        }
        if (closeSupport.hasInFlightCloseOrder(task)) {
            return reject(protection, cmd, statusBefore, "CLOSE_IN_FLIGHT",
                    "该交易存在在途平仓单，不能 REARM", now);
        }
        List<ProtectionLeg> legs = legRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        List<ProtectionLeg> unknownLegs = PositionProtectionRules.unknownLegs(legs);
        if (!unknownLegs.isEmpty() && !cmd.acknowledgeUnknownLegs()) {
            return reject(protection, cmd, statusBefore, "LEG_UNKNOWN_PENDING",
                    "存在状态未知的保护腿（SUBMITTING/UNKNOWN/CANCEL_UNKNOWN），请核对后人工确认", now);
        }
        List<Long> resolvedLegIds = resolveUnknownLegs(protection, unknownLegs, cmd, now);

        // R29 C1：合法 REARM 必须彻底解除撤腿闩锁与旧兜底引用，交由执行器按新代次重挂。
        protection.setStatus(PositionProtection.STATUS_ATTACHING);
        protection.setRetryCount(0);
        protection.setNextRetryAt(now);
        protection.setLastError(null);
        protection.setLastDetail(null);
        protection.setCancelRequestedAt(null);
        protection.setFallbackOrderId(null);
        protection.setFallbackRequestedAt(null);
        protection.setUpdatedAt(now);
        protectionRepository.saveAndFlush(protection);

        String outcome = "REARMED";
        List<Long> ackIds = cmd.acknowledgeUnknownLegs() ? resolvedLegIds : null;
        String result = resultJson(true, null, false, statusBefore,
                PositionProtection.STATUS_ATTACHING, null, outcome, cmd.action(), ackIds);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, PositionProtection.STATUS_ATTACHING, null, result, now);
        Map<String, Object> eventDetail = detail(
                cmd.action(), outcome, statusBefore, PositionProtection.STATUS_ATTACHING, null);
        if (cmd.acknowledgeUnknownLegs()) {
            putAcknowledge(eventDetail, ackIds);
        }
        recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_APPLIED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, true, false, null,
                statusBefore, PositionProtection.STATUS_ATTACHING, null, null, null);
    }

    private ActionExecution applyAcceptAlertOnly(
            PositionProtection protection, ActionCommand cmd, String statusBefore) {
        Instant now = Instant.now();
        if (PositionProtection.TERMINAL_STATUSES.contains(statusBefore)) {
            return reject(protection, cmd, statusBefore, "PROTECTION_STATE_INVALID",
                    "终态保护不能切换仅告警：" + statusBefore, now);
        }
        if (PositionProtection.STATUS_FALLBACK_CLOSE.equals(statusBefore)) {
            return reject(protection, cmd, statusBefore, "FALLBACK_IN_FLIGHT",
                    "兜底平仓进行中，不能切换仅告警", now);
        }
        String statusAfter = ALERT_ONLY_STATUSES.contains(statusBefore)
                ? PositionProtection.STATUS_ALERT_ONLY
                : statusBefore;
        protection.setFallbackMode(PositionProtection.FALLBACK_MODE_ALERT_ONLY);
        protection.setStatus(statusAfter);
        protection.setUpdatedAt(now);
        protectionRepository.saveAndFlush(protection);

        String outcome = "ALERT_ONLY_ACCEPTED";
        Map<String, Object> eventDetail = detail(
                cmd.action(), outcome, statusBefore, statusAfter, null);
        eventDetail.put("fallbackMode", PositionProtection.FALLBACK_MODE_ALERT_ONLY);
        String result = resultJson(true, null, false, statusBefore, statusAfter, null,
                outcome, cmd.action(), null);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, statusAfter, null, result, now);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_ALERT_ONLY_ACCEPTED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, true, false, null,
                statusBefore, statusAfter, null, null, null);
    }

    private ActionExecution applyMarkResolved(
            TradeTask task, PositionProtection protection, ActionCommand cmd, String statusBefore) {
        Instant now = Instant.now();
        if (closeSupport.positionQuantity(task).signum() > 0) {
            return reject(protection, cmd, statusBefore, "POSITION_OPEN",
                    "该交易持仓尚未归零，不能标记已解决", now);
        }
        if (PositionProtection.TERMINAL_STATUSES.contains(statusBefore)) {
            String outcome = "ALREADY_CLOSED";
            String result = resultJson(true, null, false, statusBefore, statusBefore, null,
                    outcome, cmd.action(), null);
            recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                    statusBefore, statusBefore, null, result, now);
            recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_APPLIED,
                    detail(cmd.action(), outcome, statusBefore, statusBefore, null),
                    cmd.actor(), cmd.reason(), now);
            return new ActionExecution(
                    protection.getId(), cmd.action(), outcome, true, false, null,
                    statusBefore, statusBefore, null, null, null);
        }
        List<ProtectionLeg> legs = legRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        if (PositionProtectionRules.hasBlockingLegs(legs)) {
            return reject(protection, cmd, statusBefore, "LEG_IN_FLIGHT",
                    "存在在途保护腿（PENDING/OPEN/TRIGGERED/CANCEL_PENDING），不能标记已解决", now);
        }
        List<ProtectionLeg> unknownLegs = PositionProtectionRules.unknownLegs(legs);
        if (!unknownLegs.isEmpty() && !cmd.acknowledgeUnknownLegs()) {
            return reject(protection, cmd, statusBefore, "LEG_UNKNOWN_PENDING",
                    "存在状态未知的保护腿（SUBMITTING/UNKNOWN/CANCEL_UNKNOWN），请核对后人工确认", now);
        }
        List<Long> resolvedLegIds = resolveUnknownLegs(protection, unknownLegs, cmd, now);

        protection.setStatus(PositionProtection.STATUS_CLOSED);
        protection.setClosedAt(now);
        protection.setCancelRequestedAt(now);
        protection.setUpdatedAt(now);
        protectionRepository.saveAndFlush(protection);

        String outcome = "RESOLVED";
        Map<String, Object> eventDetail = detail(
                cmd.action(), outcome, statusBefore, PositionProtection.STATUS_CLOSED, null);
        eventDetail.put("manual", true);
        List<Long> ackIds = cmd.acknowledgeUnknownLegs() ? resolvedLegIds : null;
        if (cmd.acknowledgeUnknownLegs()) {
            putAcknowledge(eventDetail, ackIds);
        }
        String result = resultJson(true, null, false, statusBefore,
                PositionProtection.STATUS_CLOSED, null, outcome, cmd.action(), ackIds);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, PositionProtection.STATUS_CLOSED, null, result, now);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_CLOSED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, true, false, null,
                statusBefore, PositionProtection.STATUS_CLOSED, null, null, null);
    }

    private ActionExecution applyFallbackClose(
            TradeTask task, PositionProtection protection, ActionCommand cmd, String statusBefore) {
        Instant now = Instant.now();
        if (PositionProtection.TERMINAL_STATUSES.contains(statusBefore)) {
            return finishFallbackWithoutOrder(protection, cmd, statusBefore, "ALREADY_CLOSED",
                    ProtectionEvent.TYPE_FALLBACK_ALREADY_CLOSED, "兜底平仓：保护已终态", now);
        }
        List<Position> positions = closeSupport.taskPositions(task);
        if (positions.isEmpty()) {
            return finishFallbackWithoutOrder(protection, cmd, statusBefore, "NO_POSITION",
                    ProtectionEvent.TYPE_FALLBACK_NO_POSITION, "兜底平仓：该交易无持仓", now);
        }
        List<Order> inFlight = closeSupport.findInFlightCloseOrders(task);
        if (!inFlight.isEmpty()) {
            Order covering = closeSupport.findCoveringInFlightCloseOrder(task);
            if (covering == null) {
                if (closeSupport.findEligibleInFlightCloseOrders(task).isEmpty()) {
                    // R30 F-73：在途单全处于撤单流程或平台已终态，不能当作可复用覆盖；
                    // 等待其终态后再兜底全平。
                    return retryable(cmd, statusBefore, "CLOSE_CANCEL_IN_FLIGHT",
                            "在途平仓单处于撤单流程或平台已终态，等待其终态后再兜底全平");
                }
                return retryable(cmd, statusBefore, "PARTIAL_CLOSE_IN_FLIGHT",
                        "在途平仓单未覆盖该交易全部剩余持仓，等待其终态后再兜底全平");
            }
            protection.setStatus(PositionProtection.STATUS_FALLBACK_CLOSE);
            protection.setFallbackOrderId(covering.getId());
            if (protection.getFallbackRequestedAt() == null) {
                protection.setFallbackRequestedAt(now);
            }
            if (protection.getCancelRequestedAt() == null) {
                protection.setCancelRequestedAt(now);
            }
            protection.setUpdatedAt(now);
            protectionRepository.saveAndFlush(protection);

            String outcome = "EXISTING_CLOSE";
            String code = "EXISTING_CLOSE";
            String result = resultJson(true, code, false, statusBefore,
                    PositionProtection.STATUS_FALLBACK_CLOSE, covering.getPublicId(),
                    outcome, cmd.action(), null);
            Map<String, Object> eventDetail = detail(cmd.action(), outcome, statusBefore,
                    PositionProtection.STATUS_FALLBACK_CLOSE, covering.getPublicId());
            recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                    statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, null, result, now);
            recordEvent(protection.getId(), ProtectionEvent.TYPE_FALLBACK_EXISTING_CLOSE,
                    eventDetail, cmd.actor(), cmd.reason(), now);
            return new ActionExecution(
                    protection.getId(), cmd.action(), outcome, true, false, code,
                    statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, covering.getPublicId(),
                    null, null);
        }
        ClosePreflightPrep prep = cmd.preflightPrep();
        if (prep != null && prep.failure() != null) {
            String code = errorCodeOf(prep.failure());
            if (RETRYABLE_FALLBACK_CODES.contains(code)) {
                return retryable(cmd, statusBefore, code, prep.failure().getMessageZh());
            }
            return failFallback(protection, cmd, statusBefore, prep.failure());
        }
        boolean realTask = PositionProtectionCloseSupport.isRealTask(task);
        if (realTask) {
            if (prep == null
                    || !PositionProtectionCloseSupport.samePositionSnapshot(prep.snapshot(), positions)
                    || positions.stream().anyMatch(p -> !prep.preflights().containsKey(p.getId()))) {
                return retryable(cmd, statusBefore, "POSITION_CHANGED",
                        "持仓在等待资金桶门期间发生变化，请重试");
            }
        }
        Account account = accountRepository.findById(task.getAccountId()).orElse(null);
        User user = userRepository.findById(task.getUserId()).orElse(null);
        if (account == null || user == null) {
            return failFallback(protection, cmd, statusBefore,
                    new ApiException(
                            ErrorCode.CONFLICT, HttpStatus.CONFLICT, "ACCOUNT_OR_USER_MISSING")
                            .withMessageZh("账户或用户不存在，无法兜底平仓"));
        }
        AuthUserPrincipal principal = new AuthUserPrincipal(
                user.getPublicId(), user.getId(), user.getRole(), user.getTokenVersion());
        String accountPublicId = account.getPublicId().toString();
        Long protectionId = protection.getId();
        UUID firstOrderPublicId = null;
        try {
            for (Position position : positions) {
                OrderResponse response;
                if (realTask) {
                    response = paperPositionService.closePositionShareWithPreflight(
                            principal, accountPublicId, position, null,
                            prep.preflights().get(position.getId()));
                } else {
                    response = paperPositionService.closePositionShare(
                            principal, accountPublicId, position, null);
                }
                if (firstOrderPublicId == null) {
                    firstOrderPublicId = response.publicId();
                }
            }
        } catch (ApiException ex) {
            // 内层 PaperPositionService(@Transactional REQUIRED) 抛 ApiException 会把共享事务标为
            // rollback-only；这里不能捕获后正常返回（否则外层提交抛 UnexpectedRollbackException，
            // FAILED/事件全部丢失）。包装专用异常抛出事务边界让整体回滚，由门面在回滚后以独立事务
            // 调用 recordFallbackFailure 落库，再向 REST/内部接口返回原始错误。
            throw new FallbackCloseFailedException(ex, protectionId, statusBefore);
        }

        // createRealOrder 会 clear 持久化上下文；重新读取保护行以保留/同步 cancel_requested_at。
        PositionProtection fresh = protectionRepository.findByIdForUpdate(protectionId)
                .orElse(protection);
        Long firstOrderId = firstOrderPublicId == null
                ? null
                : orderRepository.findByPublicId(firstOrderPublicId).map(Order::getId).orElse(null);
        Instant doneAt = Instant.now();
        fresh.setStatus(PositionProtection.STATUS_FALLBACK_CLOSE);
        if (firstOrderId != null) {
            fresh.setFallbackOrderId(firstOrderId);
        }
        if (fresh.getFallbackRequestedAt() == null) {
            fresh.setFallbackRequestedAt(doneAt);
        }
        if (fresh.getCancelRequestedAt() == null) {
            fresh.setCancelRequestedAt(doneAt);
        }
        fresh.setUpdatedAt(doneAt);
        protectionRepository.saveAndFlush(fresh);

        String outcome = "CLOSE_SUBMITTED";
        String code = "CLOSE_SUBMITTED";
        String result = resultJson(true, code, false, statusBefore,
                PositionProtection.STATUS_FALLBACK_CLOSE, firstOrderPublicId, outcome, cmd.action(), null);
        Map<String, Object> eventDetail = detail(cmd.action(), outcome, statusBefore,
                PositionProtection.STATUS_FALLBACK_CLOSE, firstOrderPublicId);
        recordAction(protectionId, cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, null, result, doneAt);
        recordEvent(protectionId, ProtectionEvent.TYPE_FALLBACK_SUBMITTED,
                eventDetail, cmd.actor(), cmd.reason(), doneAt);
        return new ActionExecution(
                protectionId, cmd.action(), outcome, true, false, code,
                statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, firstOrderPublicId,
                null, null);
    }

    /**
     * NO_POSITION / ALREADY_CLOSED：C2 语义为 applied=false、动作行 REJECTED、保护状态不变、
     * 写对应的领域事件（不再用 manual_action_applied）。REST 仍返回 200。
     */
    private ActionExecution finishFallbackWithoutOrder(
            PositionProtection protection,
            ActionCommand cmd,
            String statusBefore,
            String code,
            String eventType,
            String messageZh,
            Instant now) {
        String statusAfter = statusBefore;
        String outcome = code;
        String result = resultJson(false, code, false, statusBefore, statusAfter, null,
                outcome, cmd.action(), null);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_REJECTED,
                statusBefore, statusAfter, code, result, now);
        Map<String, Object> eventDetail = detail(cmd.action(), outcome, statusBefore, statusAfter, null);
        eventDetail.put("errorCode", code);
        eventDetail.put("messageZh", messageZh);
        recordEvent(protection.getId(), eventType,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, false, false, code,
                statusBefore, statusAfter, null, null, null);
    }

    /**
     * C2 可重试冲突：不建单、不写/不改动作行、不改保护状态、不写 fallback_failed（零持久化）。
     * REST 由 facade 以 409 + code 拒绝；内部接口返回 200 + applied=false + retryable=true。
     */
    private ActionExecution retryable(
            ActionCommand cmd, String statusBefore, String code, String messageZh) {
        ApiException rejection = new ApiException(
                ErrorCode.CONFLICT, HttpStatus.CONFLICT, code)
                .withMessageZh(messageZh == null || messageZh.isBlank() ? code : messageZh);
        return new ActionExecution(
                cmd.protectionId(), cmd.action(), code, false, true, code,
                statusBefore, statusBefore, null, rejection, null);
    }

    private ActionExecution reject(
            PositionProtection protection,
            ActionCommand cmd,
            String status,
            String code,
            String messageZh,
            Instant now) {
        String result = resultJson(false, code, false, status, status, null,
                "REJECTED", cmd.action(), null);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_REJECTED,
                status, status, code, result, now);
        Map<String, Object> eventDetail = detail(cmd.action(), "REJECTED", status, status, null);
        eventDetail.put("errorCode", code);
        eventDetail.put("messageZh", messageZh);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_REJECTED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        ApiException rejection = new ApiException(
                ErrorCode.CONFLICT, HttpStatus.CONFLICT, code)
                .withMessageZh(messageZh);
        return new ActionExecution(
                protection.getId(), cmd.action(), "REJECTED", false, false, code,
                status, status, null, rejection, null);
    }

    /**
     * REST 人工动作遇可重试冲突后的独立事务审计落库（R29 返工 2）：写一条 REJECTED 动作行
     * （result 含 applied=false, retryable=true）与一条 manual_action_rejected 事件；
     * 不改保护状态、不建单、不写 fallback_failed。内部接口不调用本方法（保持零持久化）。
     */
    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void recordRetryableRejection(ActionCommand cmd, String code, String messageZh) {
        long protectionId = cmd.protectionId();
        Instant now = Instant.now();
        String status = protectionRepository.findById(protectionId)
                .map(PositionProtection::getStatus)
                .orElse(null);
        String result = resultJson(false, code, true, status, status, null,
                "REJECTED", cmd.action(), null);
        recordAction(protectionId, cmd, ProtectionAction.STATUS_REJECTED,
                status, status, code, result, now);
        Map<String, Object> eventDetail = detail(cmd.action(), "REJECTED", status, status, null);
        eventDetail.put("errorCode", code);
        eventDetail.put("messageZh", messageZh);
        eventDetail.put("retryable", true);
        recordEvent(protectionId, ProtectionEvent.TYPE_MANUAL_ACTION_REJECTED,
                eventDetail, cmd.actor(), cmd.reason(), now);
    }

    /**
     * 兜底平仓内层事务失败后的独立事务落库：沿用同一锁序（门 → 任务行 → 保护行 FOR UPDATE）。
     * 保护已终态（CLOSED/VOIDED）时只记 FAILED 动作与 fallback_failed 事件；否则置
     * MANUAL_REVIEW、last_error='FALLBACK_REJECTED'、last_detail 并写动作/事件。
     */
    @Transactional
    public ActionExecution recordFallbackFailure(
            ActionCommand cmd, String statusBefore, ApiException failure) {
        long taskId = cmd.taskId();
        long protectionId = cmd.protectionId();
        List<ExecutionBucketGate.BucketKey> gateKeys = resolveGateKeys(taskId);
        bucketGate.lockAll(gateKeys);
        entityManager.flush();
        entityManager.clear();

        TradeTask task = taskRepository.findById(taskId).orElse(null);
        if (task == null) {
            return failureExecution(cmd, statusBefore, failure);
        }
        try {
            tradeTaskLock.lock(task);
        } catch (EntityNotFoundException ex) {
            return failureExecution(cmd, statusBefore, failure);
        }
        verifyFreshGateKeys(taskId, gateKeys);
        PositionProtection protection = protectionRepository.findByIdForUpdate(protectionId).orElse(null);
        if (protection == null || !Objects.equals(protection.getTradeTaskId(), taskId)) {
            return failureExecution(cmd, statusBefore, failure);
        }
        Instant now = Instant.now();
        String statusAfter = protection.getStatus();
        if (!PositionProtection.TERMINAL_STATUSES.contains(statusAfter)) {
            String detailText = failureText(failure);
            protection.setStatus(PositionProtection.STATUS_MANUAL_REVIEW);
            protection.setLastError("FALLBACK_REJECTED");
            protection.setLastDetail(detailText);
            protection.setUpdatedAt(now);
            protectionRepository.saveAndFlush(protection);
            statusAfter = PositionProtection.STATUS_MANUAL_REVIEW;
        }
        String code = errorCodeOf(failure);
        String result = resultJson(false, code, false, statusBefore, statusAfter, null,
                "FAILED", cmd.action(), null);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_FAILED,
                statusBefore, statusAfter, code, result, now);
        Map<String, Object> eventDetail = detail(cmd.action(), "FAILED", statusBefore, statusAfter, null);
        eventDetail.put("errorCode", code);
        eventDetail.put("message", failure.getMessage());
        eventDetail.put("messageZh", failure.getMessageZh());
        recordEvent(protection.getId(), ProtectionEvent.TYPE_FALLBACK_FAILED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), "FAILED", false, false, code,
                statusBefore, statusAfter, null, null, failure);
    }

    private ActionExecution failureExecution(
            ActionCommand cmd, String statusBefore, ApiException failure) {
        return new ActionExecution(
                cmd.protectionId(), cmd.action(), "FAILED", false, false, errorCodeOf(failure),
                statusBefore, statusBefore, null, null, failure);
    }

    private static String failureText(ApiException failure) {
        String detailText = failure.getMessage();
        if (failure.getMessageZh() != null && !failure.getMessageZh().isBlank()) {
            detailText = (detailText == null ? "" : detailText + " / ") + failure.getMessageZh();
        }
        if (detailText != null && detailText.length() > 2000) {
            detailText = detailText.substring(0, 2000);
        }
        return detailText;
    }

    private ActionExecution failFallback(
            PositionProtection protection,
            ActionCommand cmd,
            String statusBefore,
            ApiException failure) {
        Instant now = Instant.now();
        String code = errorCodeOf(failure);
        String detailText = failureText(failure);
        protection.setStatus(PositionProtection.STATUS_MANUAL_REVIEW);
        protection.setLastError("FALLBACK_REJECTED");
        protection.setLastDetail(detailText);
        protection.setUpdatedAt(now);
        protectionRepository.saveAndFlush(protection);

        String result = resultJson(false, code, false, statusBefore,
                PositionProtection.STATUS_MANUAL_REVIEW, null, "FAILED", cmd.action(), null);
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_FAILED,
                statusBefore, PositionProtection.STATUS_MANUAL_REVIEW, code, result, now);
        Map<String, Object> eventDetail = detail(cmd.action(), "FAILED", statusBefore,
                PositionProtection.STATUS_MANUAL_REVIEW, null);
        eventDetail.put("errorCode", code);
        eventDetail.put("message", failure.getMessage());
        eventDetail.put("messageZh", failure.getMessageZh());
        recordEvent(protection.getId(), ProtectionEvent.TYPE_FALLBACK_FAILED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), "FAILED", false, false, code,
                statusBefore, PositionProtection.STATUS_MANUAL_REVIEW, null, null, failure);
    }

    // ------------------------------------------------------------------
    // helpers

    /** 人工确认 UNKNOWN 类腿：SUBMITTING/UNKNOWN → REJECTED；CANCEL_UNKNOWN → CANCELLED。 */
    private List<Long> resolveUnknownLegs(
            PositionProtection protection,
            List<ProtectionLeg> unknownLegs,
            ActionCommand cmd,
            Instant now) {
        List<Long> resolvedIds = new ArrayList<>();
        for (ProtectionLeg leg : unknownLegs) {
            String before = leg.getStatus();
            String after;
            String errorCode;
            if ("CANCEL_UNKNOWN".equals(before)) {
                after = "CANCELLED";
                errorCode = "MANUAL_CONFIRMED_CANCELLED";
                leg.setCancelledAt(now);
            } else {
                after = "REJECTED";
                errorCode = "MANUAL_CONFIRMED_NOT_CREATED";
            }
            leg.setStatus(after);
            leg.setErrorCode(errorCode);
            leg.setUpdatedAt(now);
            legRepository.saveAndFlush(leg);

            String actor = cmd.actor() == null || cmd.actor().isBlank()
                    ? ProtectionEvent.ACTOR_SYSTEM
                    : cmd.actor();
            Map<String, Object> detail = new LinkedHashMap<>();
            detail.put("legId", leg.getId());
            detail.put("legType", leg.getLegType());
            detail.put("clientOrderId", leg.getClientOrderId());
            detail.put("before", before);
            detail.put("after", after);
            detail.put("actor", actor);
            detail.put("errorCode", errorCode);
            recordEvent(protection.getId(), ProtectionEvent.TYPE_LEG_MANUAL_RESOLVED,
                    detail, actor, cmd.reason(), now, leg.getId());
            resolvedIds.add(leg.getId());
        }
        return resolvedIds;
    }

    private List<ExecutionBucketGate.BucketKey> resolveGateKeys(long taskId) {
        try {
            ExecutionBucketKeyResolver.TaskScope scope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            return bucketKeyResolver.resolveDisableOrDeleteKeys(scope);
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
    }

    private void verifyFreshGateKeys(long taskId, List<ExecutionBucketGate.BucketKey> heldKeys) {
        try {
            ExecutionBucketKeyResolver.TaskScope freshScope = bucketKeyResolver.findTaskScope(taskId)
                    .orElseThrow(() -> new ExecutionBucketKeyResolver.KeyResolutionException(
                            "TASK_CHANGED", "交易不存在或已删除"));
            List<ExecutionBucketGate.BucketKey> freshKeys =
                    bucketKeyResolver.resolveDisableOrDeleteKeys(freshScope);
            if (!new TreeSet<>(heldKeys).containsAll(freshKeys)) {
                throw new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "BUCKET_CHANGED")
                        .withMessageZh("交易资金桶归属在等待期间发生变化，请重试");
            }
        } catch (ExecutionBucketKeyResolver.KeyResolutionException ex) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, ex.code())
                    .withMessageZh(ex.messageZh());
        }
    }

    private Map<String, Object> detail(
            String action, String outcome, String statusBefore, String statusAfter, UUID orderPublicId) {
        Map<String, Object> detail = new LinkedHashMap<>();
        detail.put("action", action);
        detail.put("outcome", outcome);
        detail.put("statusBefore", statusBefore);
        detail.put("statusAfter", statusAfter);
        detail.put("orderPublicId", orderPublicId == null ? null : orderPublicId.toString());
        return detail;
    }

    private Map<String, Object> resultMap(
            boolean applied,
            String code,
            boolean retryable,
            String statusBefore,
            String statusAfter,
            UUID orderPublicId,
            String outcome,
            String action) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("applied", applied);
        result.put("code", code);
        result.put("retryable", retryable);
        result.put("statusBefore", statusBefore);
        result.put("statusAfter", statusAfter);
        result.put("orderPublicId", orderPublicId == null ? null : orderPublicId.toString());
        result.put("outcome", outcome);
        result.put("action", action);
        return result;
    }

    private String resultJson(
            boolean applied,
            String code,
            boolean retryable,
            String statusBefore,
            String statusAfter,
            UUID orderPublicId,
            String outcome,
            String action,
            List<Long> resolvedLegIds) {
        Map<String, Object> result = resultMap(applied, code, retryable, statusBefore, statusAfter,
                orderPublicId, outcome, action);
        if (resolvedLegIds != null) {
            putAcknowledge(result, resolvedLegIds);
        }
        return jsonMapper.writeValueAsString(result);
    }

    private static void putAcknowledge(Map<String, Object> target, List<Long> resolvedLegIds) {
        target.put("acknowledgeUnknownLegs", true);
        target.put("resolvedLegIds", resolvedLegIds);
    }

    private void recordAction(
            Long protectionId,
            ActionCommand cmd,
            String status,
            String statusBefore,
            String statusAfter,
            String errorCode,
            String resultJson,
            Instant now) {
        ProtectionAction action = null;
        if (cmd.idempotencyKey() != null) {
            action = actionRepository
                    .findByProtectionIdAndActionAndIdempotencyKey(
                            protectionId, cmd.action(), cmd.idempotencyKey())
                    .orElse(null);
        }
        if (action == null) {
            action = new ProtectionAction();
            action.setPublicId(UUID.randomUUID());
            action.setProtectionId(protectionId);
            action.setAction(cmd.action());
            action.setActor(cmd.actor());
            action.setReason(cmd.reason());
            action.setIdempotencyKey(cmd.idempotencyKey());
            action.setCreatedAt(now);
        } else {
            if (action.getActor() == null || action.getActor().isBlank()) {
                action.setActor(cmd.actor());
            }
            if (cmd.reason() != null) {
                action.setReason(cmd.reason());
            }
        }
        action.setStatus(status);
        action.setStatusBefore(statusBefore);
        action.setStatusAfter(statusAfter);
        action.setErrorCode(errorCode == null ? null : truncate(errorCode, 64));
        action.setResult(resultJson);
        if (ProtectionAction.STATUS_APPLIED.equals(status)) {
            action.setAppliedAt(now);
        }
        actionRepository.saveAndFlush(action);
    }

    private void recordEvent(
            Long protectionId,
            String eventType,
            Map<String, Object> detail,
            String actor,
            String reason,
            Instant now) {
        recordEvent(protectionId, eventType, detail, actor, reason, now, null);
    }

    private void recordEvent(
            Long protectionId,
            String eventType,
            Map<String, Object> detail,
            String actor,
            String reason,
            Instant now,
            Long legId) {
        ProtectionEvent event = new ProtectionEvent();
        event.setProtectionId(protectionId);
        event.setLegId(legId);
        event.setEventType(eventType);
        event.setDetail(jsonMapper.writeValueAsString(detail));
        event.setActor(actor == null || actor.isBlank() ? ProtectionEvent.ACTOR_SYSTEM : actor);
        event.setReason(reason == null ? null : truncate(reason, 500));
        event.setCreatedAt(now);
        eventRepository.save(event);
    }

    private ActionExecution replay(ProtectionAction action, ActionCommand cmd) {
        JsonNode node = null;
        try {
            if (action.getResult() != null && !action.getResult().isBlank()) {
                node = jsonMapper.readTree(action.getResult());
            }
        } catch (RuntimeException ignored) {
            node = null;
        }
        JsonNode appliedNode = node == null ? null : node.get("applied");
        boolean applied = appliedNode != null && !appliedNode.isNull()
                && appliedNode.isBoolean() && appliedNode.asBoolean();
        String code = text(node == null ? null : node.get("code"));
        String statusBefore = text(node == null ? null : node.get("statusBefore"));
        String statusAfter = text(node == null ? null : node.get("statusAfter"));
        UUID orderPublicId = parseUuidOrNull(
                text(node == null ? null : node.get("orderPublicId")));
        String outcome = text(node == null ? null : node.get("outcome"));
        // C3：APPLIED 行回放时 retryable 恒为 false。
        return new ActionExecution(
                action.getProtectionId(),
                cmd.action(),
                outcome,
                applied,
                false,
                code,
                statusBefore == null ? action.getStatusBefore() : statusBefore,
                statusAfter == null ? action.getStatusAfter() : statusAfter,
                orderPublicId,
                null,
                null);
    }

    private static String text(JsonNode node) {
        if (node == null || node.isNull() || node.isMissingNode()) {
            return null;
        }
        return node.asString();
    }

    private static UUID parseUuidOrNull(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    public static String errorCodeOf(ApiException ex) {
        String message = ex.getMessage();
        if (message == null || message.isBlank()) {
            return ex.getCode() == null ? "UNKNOWN" : ex.getCode().name();
        }
        int colon = message.indexOf(':');
        String code = colon > 0 ? message.substring(0, colon) : message;
        return truncate(code.trim(), 64);
    }

    private static String truncate(String value, int max) {
        return value.length() <= max ? value : value.substring(0, max);
    }
}
