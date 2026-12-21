package com.tradepulse.execution.api;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.ConcurrencyFailureException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.execution.AdmissionEvalContext;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.AdmissionSnapshot;
import com.tradepulse.execution.PermitConsumeResult;
import com.tradepulse.execution.PermitIssueResult;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.execution.RealExecutionPermitService;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 内部真实执行准入接口（R20，规格 §4.5）：给 Python 执行引擎在提交前复核订单。
 * 沿用 {@code InternalRiskController} 令牌模式：未配置令牌 404，令牌不符 401（常量时间比较）。
 * 订单不存在 404；非 REAL 订单 422；响应 {allowed, checks, snapshot}。
 */
@RestController
@RequiredArgsConstructor
public class InternalExecutionAdmissionController {

    public static final String TOKEN_HEADER = "X-Internal-Token";

    private final OrderRepository orderRepository;
    private final TradeTaskRepository tradeTaskRepository;
    private final RealExecutionAdmissionService admissionService;
    private final RealExecutionPermitService permitService;
    private final JsonMapper jsonMapper;

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    @PostMapping("/internal/v1/execution/admission")
    public ResponseEntity<InternalAdmissionResponse> admission(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @RequestBody(required = false) InternalAdmissionRequest request) {
        requireInternalToken(token);
        if (request == null || request.orderId() == null || request.orderId() <= 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "orderId 必须为正整数")
                    .withMessageZh("orderId 必须为正整数");
        }
        Order order = orderRepository.findById(request.orderId())
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "订单不存在")
                        .withMessageZh("订单不存在"));
        TradeTask task = order.getTradeTaskId() == null
                ? null
                : tradeTaskRepository.findById(order.getTradeTaskId()).orElse(null);
        boolean realOrder = task != null
                && TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel())
                && "LIVE".equalsIgnoreCase(order.getMode())
                && "DEEPCOIN".equalsIgnoreCase(order.getVenue())
                && order.getConnectionId() != null;
        if (!realOrder) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.UNPROCESSABLE_ENTITY, "ORDER_NOT_REAL")
                    .withMessageZh("订单不属于真实执行交易（非 REAL 订单）");
        }
        // F-29 阶段 A：无锁评估 + 录制交易所只读事实（行为与 R20 一致）
        AdmissionEvalContext evalContext = AdmissionEvalContext.recording();
        AdmissionResult result = admissionService.evaluate(
                admissionService.orderRequest(order, task), evalContext);
        if (!result.allowed()) {
            return ResponseEntity.ok(new InternalAdmissionResponse(
                    false, result.checks(), result.snapshot(), null));
        }
        // F-29 阶段 B：在固定锁序下锁定门禁行、回放阶段 A 录制并重评，仅对重评通过的结果签发
        PermitIssueResult permit;
        try {
            permit = permitService.issue(request.orderId(), result, evalContext);
        } catch (PessimisticLockingFailureException ex) {
            // lock_timeout / deadlock：事务已回滚，返回可重试 BUSY（Python 视为可重试，不拒绝订单）
            return issueBusyResponse(result);
        } catch (ConcurrencyFailureException ex) {
            return issueBusyResponse(result);
        }
        if (!permit.ok()) {
            List<AdmissionCheck> checks = new ArrayList<>(result.checks());
            checks.add(new AdmissionCheck(permit.code(), false, permit.messageZh()));
            return ResponseEntity.ok(new InternalAdmissionResponse(
                    false, List.copyOf(checks), result.snapshot(), null));
        }
        JsonNode gate = jsonMapper.readTree(permit.gateJson());
        return ResponseEntity.ok(new InternalAdmissionResponse(
                true,
                result.checks(),
                result.snapshot(),
                new Authorization(permit.token(), permit.expiresAt(), gate)));
    }

    /**
     * F-26 消费短期授权（发单前原子复核 + PENDING→SENDING CAS）。
     * 鉴权与内部准入完全一致；请求体 {orderId, token}；返回 {allowed} 或
     * {allowed:false, code, messageZh}。
     */
    @PostMapping("/internal/v1/execution/admission/consume")
    public ResponseEntity<ConsumeResponse> consume(
            @RequestHeader(value = TOKEN_HEADER, required = false) String headerToken,
            @RequestBody(required = false) ConsumeRequest request) {
        requireInternalToken(headerToken);
        if (request == null
                || request.orderId() == null
                || request.orderId() <= 0
                || request.token() == null
                || request.token().isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "orderId 必须为正整数且 token 不能为空")
                    .withMessageZh("orderId 必须为正整数且 token 不能为空");
        }
        orderRepository.findById(request.orderId())
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "订单不存在")
                        .withMessageZh("订单不存在"));
        PermitConsumeResult result;
        try {
            result = permitService.consume(request.orderId(), request.token());
        } catch (PessimisticLockingFailureException ex) {
            // PostgreSQL 55P03 lock_timeout / 40P01 deadlock：事务已回滚，返回可重试 BUSY
            return consumeBusyResponse();
        } catch (ConcurrencyFailureException ex) {
            return consumeBusyResponse();
        }
        if (result.allowed()) {
            return ResponseEntity.ok(new ConsumeResponse(true, null, null));
        }
        return ResponseEntity.ok(new ConsumeResponse(false, result.code(), result.messageZh()));
    }

    private ResponseEntity<ConsumeResponse> consumeBusyResponse() {
        PermitConsumeResult busy = PermitConsumeResult.busy();
        return ResponseEntity.ok(new ConsumeResponse(false, busy.code(), busy.messageZh()));
    }

    private ResponseEntity<InternalAdmissionResponse> issueBusyResponse(AdmissionResult phaseA) {
        PermitIssueResult busy = PermitIssueResult.busy();
        List<AdmissionCheck> checks = new ArrayList<>(phaseA.checks());
        checks.add(new AdmissionCheck(busy.code(), false, busy.messageZh()));
        return ResponseEntity.ok(new InternalAdmissionResponse(
                false, List.copyOf(checks), phaseA.snapshot(), null));
    }

    private void requireInternalToken(String token) {
        if (internalToken == null || internalToken.isBlank()) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "内部真实执行准入未启用")
                    .withMessageZh("内部真实执行准入未启用");
        }
        if (token == null || token.isBlank() || !MessageDigest.isEqual(
                internalToken.getBytes(StandardCharsets.UTF_8),
                token.getBytes(StandardCharsets.UTF_8))) {
            throw new ApiException(
                    ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "内部令牌缺失或不匹配")
                    .withMessageZh("内部令牌缺失或不匹配");
        }
    }

    public record InternalAdmissionRequest(Long orderId) {
    }

    public record InternalAdmissionResponse(
            boolean allowed,
            List<AdmissionCheck> checks,
            AdmissionSnapshot snapshot,
            Authorization authorization) {
    }

    /** 短期授权响应：token 为 32 位大写 hex，gate 为签发时的完整复核快照。 */
    public record Authorization(String token, Instant expiresAt, JsonNode gate) {
    }

    public record ConsumeRequest(Long orderId, String token) {
    }

    public record ConsumeResponse(
            boolean allowed,
            @JsonInclude(JsonInclude.Include.NON_NULL) String code,
            @JsonInclude(JsonInclude.Include.NON_NULL) String messageZh) {
    }
}
