package com.tradepulse.protection.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.execution.ExecutionBucketGate;
import com.tradepulse.execution.ExecutionBucketKeyResolver;
import com.tradepulse.execution.domain.OrderSubmitIntent;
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
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionActionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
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
 * 保护动作处理器（R28）：REST 人工处置与内部自动兜底共用。
 *
 * <p>锁序：{@code bucketGate.lockAll(该任务的 disable/delete 键集)} → {@code tradeTaskLock.lock(task)}
 * → 保护行 FOR UPDATE（与 disable 一致）。交易所在内的只读预检在锁前完成（见
 * {@link PositionProtectionCloseSupport#prepareClosePreflight}），锁内只回放录制事实。
 *
 * <p>动作结果在事务内提交（含 409 拒绝与兜底失败记录），facade 在提交后再决定抛错，
 * 确保每次动作都留下 protection_actions 与 protection_events。
 */
@Service
@RequiredArgsConstructor
public class PositionProtectionActionExecutor {

    private static final Set<String> TERMINAL_INTENT_STATES = Set.of(
            OrderSubmitIntent.STATE_FILLED,
            OrderSubmitIntent.STATE_CANCELED,
            OrderSubmitIntent.STATE_REJECTED);
    private static final Set<String> ALERT_ONLY_STATUSES = Set.of(
            PositionProtection.STATUS_PENDING,
            PositionProtection.STATUS_RETRY_WAIT,
            PositionProtection.STATUS_RETRY_EXHAUSTED,
            PositionProtection.STATUS_MANUAL_REVIEW);

    private final PositionProtectionRepository protectionRepository;
    private final ProtectionActionRepository actionRepository;
    private final ProtectionEventRepository eventRepository;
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
        verifyFreshGateKeys(taskId, gateKeys);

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
        if (hasInFlightFallback(protection)) {
            return reject(protection, cmd, statusBefore, "FALLBACK_IN_FLIGHT",
                    "兜底平仓仍在途，不能 REARM", now);
        }
        protection.setStatus(PositionProtection.STATUS_ATTACHING);
        protection.setRetryCount(0);
        protection.setNextRetryAt(now);
        protection.setLastError(null);
        protection.setLastDetail(null);
        protection.setUpdatedAt(now);
        protectionRepository.saveAndFlush(protection);

        String outcome = "REARMED";
        String result = resultJson(true, null, statusBefore,
                PositionProtection.STATUS_ATTACHING, null, outcome, cmd.action());
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, PositionProtection.STATUS_ATTACHING, null, result, now);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_APPLIED,
                detail(cmd.action(), outcome, statusBefore, PositionProtection.STATUS_ATTACHING, null),
                cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, true, null,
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
        String result = resultJson(true, null, statusBefore, statusAfter, null, outcome, cmd.action());
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, statusAfter, null, result, now);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_ALERT_ONLY_ACCEPTED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, true, null,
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
            String result = resultJson(true, null, statusBefore, statusBefore, null, outcome, cmd.action());
            recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                    statusBefore, statusBefore, null, result, now);
            recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_APPLIED,
                    detail(cmd.action(), outcome, statusBefore, statusBefore, null),
                    cmd.actor(), cmd.reason(), now);
            return new ActionExecution(
                    protection.getId(), cmd.action(), outcome, true, null,
                    statusBefore, statusBefore, null, null, null);
        }
        protection.setStatus(PositionProtection.STATUS_CLOSED);
        protection.setClosedAt(now);
        protection.setCancelRequestedAt(now);
        protection.setUpdatedAt(now);
        protectionRepository.saveAndFlush(protection);

        String outcome = "RESOLVED";
        Map<String, Object> eventDetail = detail(
                cmd.action(), outcome, statusBefore, PositionProtection.STATUS_CLOSED, null);
        eventDetail.put("manual", true);
        String result = resultJson(true, null, statusBefore, PositionProtection.STATUS_CLOSED,
                null, outcome, cmd.action());
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, PositionProtection.STATUS_CLOSED, null, result, now);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_CLOSED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, true, null,
                statusBefore, PositionProtection.STATUS_CLOSED, null, null, null);
    }

    private ActionExecution applyFallbackClose(
            TradeTask task, PositionProtection protection, ActionCommand cmd, String statusBefore) {
        Instant now = Instant.now();
        if (PositionProtection.TERMINAL_STATUSES.contains(statusBefore)) {
            return finishFallbackWithoutOrder(protection, cmd, statusBefore, "ALREADY_CLOSED",
                    true, null, now);
        }
        Order existing = closeSupport.findInFlightCloseOrder(task);
        if (existing != null) {
            protection.setStatus(PositionProtection.STATUS_FALLBACK_CLOSE);
            if (protection.getFallbackOrderId() == null) {
                protection.setFallbackOrderId(existing.getId());
            }
            if (protection.getFallbackRequestedAt() == null) {
                protection.setFallbackRequestedAt(now);
            }
            protection.setUpdatedAt(now);
            protectionRepository.saveAndFlush(protection);

            String outcome = "EXISTING_CLOSE";
            String result = resultJson(true, null, statusBefore,
                    PositionProtection.STATUS_FALLBACK_CLOSE, existing.getPublicId(), outcome, cmd.action());
            Map<String, Object> eventDetail = detail(cmd.action(), outcome, statusBefore,
                    PositionProtection.STATUS_FALLBACK_CLOSE, existing.getPublicId());
            recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                    statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, null, result, now);
            recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_APPLIED,
                    eventDetail, cmd.actor(), cmd.reason(), now);
            return new ActionExecution(
                    protection.getId(), cmd.action(), outcome, true, null,
                    statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, existing.getPublicId(),
                    null, null);
        }
        List<Position> positions = closeSupport.taskPositions(task);
        if (positions.isEmpty()) {
            return finishFallbackWithoutOrder(protection, cmd, statusBefore, "NO_POSITION",
                    true, "NO_POSITION", now);
        }
        ClosePreflightPrep prep = cmd.preflightPrep();
        if (prep != null && prep.failure() != null) {
            return failFallback(protection, cmd, statusBefore, prep.failure());
        }
        boolean realTask = PositionProtectionCloseSupport.isRealTask(task);
        if (realTask) {
            if (prep == null
                    || !PositionProtectionCloseSupport.samePositionSnapshot(prep.snapshot(), positions)
                    || positions.stream().anyMatch(p -> !prep.preflights().containsKey(p.getId()))) {
                return failFallback(protection, cmd, statusBefore,
                        new ApiException(
                                ErrorCode.CONFLICT, HttpStatus.CONFLICT, "POSITION_CHANGED")
                                .withMessageZh("持仓在等待资金桶门期间发生变化，请重试"));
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
        String result = resultJson(true, null, statusBefore,
                PositionProtection.STATUS_FALLBACK_CLOSE, firstOrderPublicId, outcome, cmd.action());
        Map<String, Object> eventDetail = detail(cmd.action(), outcome, statusBefore,
                PositionProtection.STATUS_FALLBACK_CLOSE, firstOrderPublicId);
        recordAction(protectionId, cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, null, result, doneAt);
        recordEvent(protectionId, ProtectionEvent.TYPE_FALLBACK_SUBMITTED,
                eventDetail, cmd.actor(), cmd.reason(), doneAt);
        return new ActionExecution(
                protectionId, cmd.action(), outcome, true, null,
                statusBefore, PositionProtection.STATUS_FALLBACK_CLOSE, firstOrderPublicId,
                null, null);
    }

    private ActionExecution finishFallbackWithoutOrder(
            PositionProtection protection,
            ActionCommand cmd,
            String statusBefore,
            String outcome,
            boolean applied,
            String code,
            Instant now) {
        String statusAfter = statusBefore;
        String result = resultJson(applied, code, statusBefore, statusAfter, null, outcome, cmd.action());
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_APPLIED,
                statusBefore, statusAfter, null, result, now);
        recordEvent(protection.getId(), ProtectionEvent.TYPE_MANUAL_ACTION_APPLIED,
                detail(cmd.action(), outcome, statusBefore, statusAfter, null),
                cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), outcome, applied, code,
                statusBefore, statusAfter, null, null, null);
    }

    private ActionExecution reject(
            PositionProtection protection,
            ActionCommand cmd,
            String status,
            String code,
            String messageZh,
            Instant now) {
        String result = resultJson(false, code, status, status, null, "REJECTED", cmd.action());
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
                protection.getId(), cmd.action(), "REJECTED", false, code,
                status, status, null, rejection, null);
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
        String result = resultJson(false, code, statusBefore, statusAfter, null, "FAILED", cmd.action());
        recordAction(protection.getId(), cmd, ProtectionAction.STATUS_FAILED,
                statusBefore, statusAfter, code, result, now);
        Map<String, Object> eventDetail = detail(cmd.action(), "FAILED", statusBefore, statusAfter, null);
        eventDetail.put("errorCode", code);
        eventDetail.put("message", failure.getMessage());
        eventDetail.put("messageZh", failure.getMessageZh());
        recordEvent(protection.getId(), ProtectionEvent.TYPE_FALLBACK_FAILED,
                eventDetail, cmd.actor(), cmd.reason(), now);
        return new ActionExecution(
                protection.getId(), cmd.action(), "FAILED", false, code,
                statusBefore, statusAfter, null, null, failure);
    }

    private ActionExecution failureExecution(
            ActionCommand cmd, String statusBefore, ApiException failure) {
        return new ActionExecution(
                cmd.protectionId(), cmd.action(), "FAILED", false, errorCodeOf(failure),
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

        String result = resultJson(false, code, statusBefore,
                PositionProtection.STATUS_MANUAL_REVIEW, null, "FAILED", cmd.action());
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
                protection.getId(), cmd.action(), "FAILED", false, code,
                statusBefore, PositionProtection.STATUS_MANUAL_REVIEW, null, null, failure);
    }

    // ------------------------------------------------------------------
    // helpers

    private boolean hasInFlightFallback(PositionProtection protection) {
        if (protection.getFallbackOrderId() == null) {
            return false;
        }
        return intentRepository.findByOrderId(protection.getFallbackOrderId())
                .map(intent -> !TERMINAL_INTENT_STATES.contains(intent.getState()))
                .orElse(false);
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

    private String resultJson(
            boolean applied,
            String code,
            String statusBefore,
            String statusAfter,
            UUID orderPublicId,
            String outcome,
            String action) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("applied", applied);
        result.put("code", code);
        result.put("statusBefore", statusBefore);
        result.put("statusAfter", statusAfter);
        result.put("orderPublicId", orderPublicId == null ? null : orderPublicId.toString());
        result.put("outcome", outcome);
        result.put("action", action);
        return jsonMapper.writeValueAsString(result);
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
        ProtectionEvent event = new ProtectionEvent();
        event.setProtectionId(protectionId);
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
        return new ActionExecution(
                action.getProtectionId(),
                cmd.action(),
                outcome,
                applied,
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
