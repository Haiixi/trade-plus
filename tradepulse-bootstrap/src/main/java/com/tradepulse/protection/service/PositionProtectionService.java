package com.tradepulse.protection.service;

import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionAction;
import com.tradepulse.protection.dto.InternalProtectionActionRequest;
import com.tradepulse.protection.dto.InternalProtectionActionResponse;
import com.tradepulse.protection.dto.ProtectionActionRequest;
import com.tradepulse.protection.dto.ProtectionActionResult;
import com.tradepulse.protection.dto.ProtectionListResponse;
import com.tradepulse.protection.dto.ProtectionView;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionActionRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskQueryService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 持仓保护应用服务（R28）：只读列表 + 人工动作 REST + Python 自动兜底内部接口。
 * 真正加锁与状态变更在 {@link PositionProtectionActionExecutor}（同一事务提交动作与审计）。
 */
@Service
@RequiredArgsConstructor
public class PositionProtectionService {

    private static final Set<String> ACTIONS = Set.of(
            ProtectionAction.ACTION_REARM,
            ProtectionAction.ACTION_FALLBACK_CLOSE,
            ProtectionAction.ACTION_ACCEPT_ALERT_ONLY,
            ProtectionAction.ACTION_MARK_RESOLVED);

    private final PositionProtectionRepository protectionRepository;
    private final ProtectionActionRepository actionRepository;
    private final PositionProtectionQueryService queryService;
    private final PositionProtectionActionExecutor actionExecutor;
    private final PositionProtectionCloseSupport closeSupport;
    private final TradeTaskQueryService tradeTaskQueryService;
    private final TradeTaskRepository tradeTaskRepository;
    private final JsonMapper jsonMapper;

    public ProtectionListResponse list(Long userId, String taskPublicId) {
        return queryService.list(userId, taskPublicId);
    }

    public ProtectionActionResult act(
            AuthUserPrincipal principal,
            String taskPublicId,
            String protectionPublicIdRaw,
            ProtectionActionRequest request) {
        String action = request == null ? null : request.action();
        String reason = request == null ? null : request.reason();
        boolean acknowledgeUnknownLegs = request != null && request.acknowledgesUnknownLegs();
        validateAction(action);
        validateReason(reason);
        if (acknowledgeUnknownLegs && (reason == null || reason.isBlank())) {
            throw validation("acknowledgeUnknownLegs=true 时必须填写 reason");
        }
        TradeTask task = tradeTaskQueryService.requireOwned(principal.getUserId(), taskPublicId);
        PositionProtection protection = requireProtectionOfTask(task, protectionPublicIdRaw);
        ClosePreflightPrep prep = ProtectionAction.ACTION_FALLBACK_CLOSE.equals(action)
                ? prepareIfNeeded(task, protection)
                : null;
        String actor = "user:" + principal.getPublicId();
        ActionCommand command = new ActionCommand(
                task.getId(), protection.getId(), action, actor, reason, null, prep,
                acknowledgeUnknownLegs);
        ActionExecution execution;
        try {
            execution = actionExecutor.execute(command);
        } catch (FallbackCloseFailedException ex) {
            actionExecutor.recordFallbackFailure(command, ex.getStatusBefore(), ex.getApiException());
            ApiException failure = ex.getApiException();
            throw new ApiException(
                    failure.getCode(), failure.getHttpStatus(), failure.getMessage())
                    .withMessageZh(failure.getMessageZh());
        }
        if (execution.retryable()) {
            // R29 返工 2：REST 人工动作的可重试冲突仍须留审计（内部接口保持零持久化）。
            actionExecutor.recordRetryableRejection(
                    command,
                    execution.code(),
                    execution.rejection() == null ? null : execution.rejection().getMessageZh());
        }
        if (execution.rejection() != null) {
            ApiException rejection = execution.rejection();
            throw new ApiException(
                    rejection.getCode(), rejection.getHttpStatus(), rejection.getMessage())
                    .withMessageZh(rejection.getMessageZh());
        }
        if (execution.failure() != null) {
            ApiException failure = execution.failure();
            throw new ApiException(
                    failure.getCode(), failure.getHttpStatus(), failure.getMessage())
                    .withMessageZh(failure.getMessageZh());
        }
        ProtectionView view = queryService.viewOf(execution.protectionId());
        return new ProtectionActionResult(
                action,
                execution.outcome(),
                execution.statusBefore(),
                execution.statusAfter(),
                execution.orderPublicId(),
                view);
    }

    public InternalProtectionActionResponse actInternal(InternalProtectionActionRequest request) {
        if (request == null
                || request.protectionPublicId() == null
                || request.protectionPublicId().isBlank()) {
            throw validation("protectionPublicId 不能为空");
        }
        String action = request.action();
        if (!ProtectionAction.ACTION_FALLBACK_CLOSE.equals(action)) {
            throw validation("action 仅支持 FALLBACK_CLOSE");
        }
        String idempotencyKey = request.idempotencyKey();
        if (idempotencyKey == null || idempotencyKey.isBlank()) {
            throw validation("idempotencyKey 不能为空");
        }
        if (idempotencyKey.length() > 80) {
            throw validation("idempotencyKey 长度不能超过 80");
        }
        validateReason(request.reason());

        UUID publicId = parseUuidOrNull(request.protectionPublicId());
        if (publicId == null) {
            throw notFound();
        }
        PositionProtection protection = protectionRepository.findByPublicId(publicId)
                .orElseThrow(() -> notFound());
        // 快速幂等路径：同 (protection, action, key) 已有 APPLIED 行，直接返回其 result，不再建单。
        Optional<ProtectionAction> existing = actionRepository
                .findByProtectionIdAndActionAndIdempotencyKey(
                        protection.getId(), action, idempotencyKey);
        if (existing.isPresent() && ProtectionAction.STATUS_APPLIED.equals(existing.get().getStatus())) {
            return parseStoredResponse(existing.get());
        }
        TradeTask task = tradeTaskRepository.findById(protection.getTradeTaskId())
                .orElseThrow(() -> notFound());
        ClosePreflightPrep prep = prepareIfNeeded(task, protection);
        ActionCommand command = new ActionCommand(
                task.getId(),
                protection.getId(),
                action,
                com.tradepulse.protection.domain.ProtectionEvent.ACTOR_SYSTEM,
                request.reason(),
                idempotencyKey,
                prep,
                false);
        ActionExecution execution;
        try {
            execution = actionExecutor.execute(command);
        } catch (FallbackCloseFailedException ex) {
            execution = actionExecutor.recordFallbackFailure(
                    command, ex.getStatusBefore(), ex.getApiException());
        }
        return new InternalProtectionActionResponse(
                execution.applied(),
                execution.code(),
                execution.retryable(),
                execution.statusBefore(),
                execution.statusAfter(),
                execution.orderPublicId() == null ? null : execution.orderPublicId().toString());
    }

    // ------------------------------------------------------------------
    // helpers

    /**
     * 仅当动作可能真正需要走 REAL 全平链路时，在锁前完成只读预检（交易所 HTTP 永不进锁）。
     * 锁内会按最新状态重新判断是否需要兜底；不需要时预检快照被忽略。
     */
    private ClosePreflightPrep prepareIfNeeded(TradeTask task, PositionProtection protection) {
        if (!PositionProtectionCloseSupport.isRealTask(task)) {
            return null;
        }
        if (PositionProtection.TERMINAL_STATUSES.contains(protection.getStatus())) {
            return null;
        }
        if (closeSupport.findInFlightCloseOrder(task) != null) {
            return null;
        }
        List<Position> positions = closeSupport.taskPositions(task);
        if (positions.isEmpty()) {
            return null;
        }
        return closeSupport.prepareClosePreflight(task, positions);
    }

    private PositionProtection requireProtectionOfTask(TradeTask task, String protectionPublicIdRaw) {
        UUID publicId = parseUuidOrNull(protectionPublicIdRaw);
        if (publicId == null) {
            throw notFound();
        }
        PositionProtection protection = protectionRepository.findByPublicId(publicId).orElse(null);
        if (protection == null || !task.getId().equals(protection.getTradeTaskId())) {
            throw notFound();
        }
        return protection;
    }

    private void validateAction(String action) {
        if (action == null || action.isBlank() || !ACTIONS.contains(action.trim())) {
            throw validation("未知的保护动作：" + action);
        }
    }

    private void validateReason(String reason) {
        if (reason != null && reason.length() > 500) {
            throw validation("reason 长度不能超过 500");
        }
    }

    private InternalProtectionActionResponse parseStoredResponse(ProtectionAction action) {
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
        return new InternalProtectionActionResponse(
                applied,
                text(node == null ? null : node.get("code")),
                false,
                text(node == null ? null : node.get("statusBefore")),
                text(node == null ? null : node.get("statusAfter")),
                text(node == null ? null : node.get("orderPublicId")));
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

    private static ApiException validation(String messageZh) {
        return new ApiException(
                ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, messageZh)
                .withMessageZh(messageZh);
    }

    private static ApiException notFound() {
        return new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "保护不存在")
                .withMessageZh("保护不存在");
    }
}
