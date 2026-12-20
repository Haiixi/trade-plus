package com.tradepulse.execution.api;

import java.util.List;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.config.DeepcoinProperties;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.response.TradeTaskView;
import com.tradepulse.trade.service.TradeTaskQueryService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 真实执行资格评估（R20，规格 §4.5）：只查本人交易/账户（否则 404），复用统一准入服务的两种口径。
 */
@Service
@RequiredArgsConstructor
public class ExecutionEligibilityService {

    private final RealExecutionAdmissionService admissionService;
    private final TradeTaskQueryService tradeTaskQueryService;
    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final DeepcoinProperties deepcoinProperties;

    @Transactional(readOnly = true)
    public ExecutionEligibilityResponse forTask(Long userId, String tradeTaskPublicId) {
        TradeTask task = tradeTaskQueryService.requireOwned(userId, tradeTaskPublicId);
        boolean armed = deepcoinProperties.armed();
        String channel = task.getExecutionChannel() == null
                ? TradeTask.EXECUTION_CHANNEL_SHADOW
                : task.getExecutionChannel();
        if (!TradeTask.EXECUTION_CHANNEL_REAL.equals(channel)) {
            // 影子交易（NULL/SHADOW）：不跑准入、不返回连接摘要与检查项
            return new ExecutionEligibilityResponse("SHADOW", armed, false, null, List.of(), List.of());
        }
        Connection connection = task.getExecutionConnectionId() == null
                ? null
                : connectionRepository.findById(task.getExecutionConnectionId()).orElse(null);
        AdmissionResult result = admissionService.evaluateTaskEligibility(task, "LONG", false);
        return toResponse("REAL", armed, result, connection);
    }

    @Transactional(readOnly = true)
    public ExecutionEligibilityResponse forAccount(
            Long userId, String accountPublicId, String instrumentId, String connectionPublicId) {
        UUID accountUuid = parseUuid(accountPublicId, "accountPublicId");
        Account account = accountRepository.findByPublicIdAndUserId(accountUuid, userId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在")
                        .withMessageZh("账户不存在"));
        String trimmedInstrument = instrumentId == null ? "" : instrumentId.trim();
        if (trimmedInstrument.isEmpty()) {
            throw validation("instrumentId 不能为空");
        }
        Connection connection;
        if (connectionPublicId != null && !connectionPublicId.isBlank()) {
            UUID connectionUuid = parseUuid(connectionPublicId, "connectionPublicId");
            connection = connectionRepository.findByPublicId(connectionUuid).orElse(null);
            if (connection == null || !userId.equals(connection.getUserId())) {
                throw new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "执行连接不存在")
                        .withMessageZh("执行连接不存在");
            }
        } else {
            // 未显式选择连接时回退账户已绑定的连接（如有）
            connection = connectionRepository.findByAccountId(account.getId()).orElse(null);
        }
        AdmissionResult result = admissionService.evaluateAccountEligibility(
                userId, account.getId(), trimmedInstrument,
                connection == null ? null : connection.getId());
        return toResponse("REAL", deepcoinProperties.armed(), result, connection);
    }

    private static ExecutionEligibilityResponse toResponse(
            String channel, boolean armed, AdmissionResult result, Connection connection) {
        List<String> blocked = result.checks().stream()
                .filter(check -> !check.passed())
                .map(AdmissionCheck::code)
                .toList();
        return new ExecutionEligibilityResponse(
                channel,
                armed,
                result.allowed(),
                connection == null ? null : summaryOf(connection),
                result.checks(),
                blocked);
    }

    public static TradeTaskView.ExecutionConnection summaryOf(Connection connection) {
        return new TradeTaskView.ExecutionConnection(
                connection.getPublicId(),
                connection.getVenue(),
                connection.getNetwork(),
                connection.getLabel(),
                connection.getStatus(),
                connection.getStatusReason());
    }

    private static UUID parseUuid(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw validation(field + " 不能为空");
        }
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            throw validation(field + " 必须是 UUID");
        }
    }

    private static ApiException validation(String messageZh) {
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, messageZh)
                .withMessageZh(messageZh);
    }
}
