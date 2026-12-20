package com.tradepulse.execution.api;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.execution.AdmissionResult;
import com.tradepulse.execution.AdmissionSnapshot;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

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

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    @PostMapping("/internal/v1/execution/admission")
    public ResponseEntity<InternalAdmissionResponse> admission(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @RequestBody(required = false) InternalAdmissionRequest request) {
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
        AdmissionResult result = admissionService.evaluate(admissionService.orderRequest(order, task));
        return ResponseEntity.ok(new InternalAdmissionResponse(
                result.allowed(), result.checks(), result.snapshot()));
    }

    public record InternalAdmissionRequest(Long orderId) {
    }

    public record InternalAdmissionResponse(
            boolean allowed, List<AdmissionCheck> checks, AdmissionSnapshot snapshot) {
    }
}
