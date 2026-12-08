package com.tradepulse.position.api;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Locale;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.support.OrderRiskEvaluation;
import com.tradepulse.paper.support.OrderRiskEvaluationRequest;
import com.tradepulse.paper.support.OrderRiskGate;
import com.tradepulse.position.dto.request.InternalRiskEvaluateRequest;
import com.tradepulse.position.service.SignalBlockAlertService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 内部风控评估接口（给 Python 执行引擎）：与 /api/v1/risk/precheck 共用同一检查实现。
 *
 * <p>路径 /internal/v1/risk/evaluate 在 SecurityConfig 中 permitAll，由控制器自行校验令牌：
 * 服务端未配置 {@code tradepulse.internal-token} → 404；请求头缺失或不符 → 401（常量时间比较）。
 * 通过则按 source 执行与直接下单完全相同的评估（减仓放行；SIGNAL 不写快照）。
 *
 * <p>SIGNAL 评估被拒时发一条告警事件（见 {@link SignalBlockAlertService}，60 分钟节流）；
 * 直接下单 / 计划单被拒不发——调用方当场拿到 422。
 */
@RestController
@RequiredArgsConstructor
public class InternalRiskController {

    public static final String TOKEN_HEADER = "X-Internal-Token";

    private final AccountRepository accountRepository;
    private final OrderRiskGate orderRiskGate;
    private final SignalBlockAlertService signalBlockAlertService;

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    @PostMapping("/internal/v1/risk/evaluate")
    public ResponseEntity<OrderRiskEvaluation> evaluate(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @RequestBody InternalRiskEvaluateRequest request) {
        if (internalToken == null || internalToken.isBlank()) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "内部风控评估未启用");
        }
        if (token == null || token.isBlank() || !MessageDigest.isEqual(
                internalToken.getBytes(StandardCharsets.UTF_8),
                token.getBytes(StandardCharsets.UTF_8))) {
            throw new ApiException(ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "内部令牌缺失或不匹配");
        }
        if (request.accountId() == null || request.accountId() <= 0) {
            throw badRequest("accountId 必须为正整数");
        }
        String side = parseSide(request.side());
        String source = parseSource(request.source());
        BigDecimal qty = positiveDecimal(request.qty(), "qty");
        BigDecimal price = positiveDecimal(request.price(), "price");
        if (request.instrumentId() == null || request.instrumentId().isBlank()) {
            throw badRequest("instrumentId 不能为空");
        }
        Account account = accountRepository
                .findById(request.accountId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "账户不存在"));
        OrderRiskEvaluation evaluation = orderRiskGate.evaluate(new OrderRiskEvaluationRequest(
                account.getId(),
                request.instrumentId().trim(),
                side,
                qty.toPlainString(),
                price.toPlainString(),
                request.stop(),
                request.leverage(),
                request.period(),
                source,
                request.strategyId(),
                request.mode(),
                null));
        if (OrderRiskEvaluationRequest.SOURCE_SIGNAL.equals(source)) {
            signalBlockAlertService.publishIfBlocked(account, request, evaluation);
        }
        return ResponseEntity.ok(evaluation);
    }

    private static String parseSide(String raw) {
        String side = raw == null ? "" : raw.trim().toUpperCase(Locale.ROOT);
        if (!"BUY".equals(side) && !"SELL".equals(side)) {
            throw badRequest("side 取值必须为 BUY 或 SELL");
        }
        return side;
    }

    private static String parseSource(String raw) {
        if (raw == null || raw.isBlank()) {
            return OrderRiskEvaluationRequest.SOURCE_DIRECT;
        }
        String source = raw.trim().toUpperCase(Locale.ROOT);
        if (!OrderRiskEvaluationRequest.SOURCE_SIGNAL.equals(source)
                && !OrderRiskEvaluationRequest.SOURCE_DIRECT.equals(source)
                && !OrderRiskEvaluationRequest.SOURCE_PLAN.equals(source)) {
            throw badRequest("source 取值必须为 SIGNAL、DIRECT 或 PLAN");
        }
        return source;
    }

    private static BigDecimal positiveDecimal(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw badRequest(field + " 不能为空");
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.signum() <= 0) {
                throw badRequest(field + " 必须为正数");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw badRequest(field + " 必须是十进制字符串");
        }
    }

    private static ApiException badRequest(String message) {
        // 调用点传入的 message 均为中文文案，直接透传为中文消息
        return new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, message)
                .withMessageZh(message);
    }
}
