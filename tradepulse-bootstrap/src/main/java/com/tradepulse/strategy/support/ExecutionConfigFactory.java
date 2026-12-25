package com.tradepulse.strategy.support;

import java.math.BigDecimal;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Component;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Component
@RequiredArgsConstructor
public class ExecutionConfigFactory {

    public static final Set<String> SUPPORTED_INTERVALS =
            Set.of("1m", "5m", "15m", "1h", "4h", "1d", "1w", "1M", "1y");

    private static final String MODE_OFF = "OFF";
    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String ASSET_CN_STOCK = "CN_STOCK";
    private static final int CN_STOCK_LOT = 100;

    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final StrategyAllocationRepository allocationRepository;

    public Map<String, Object> fromRequest(
            AuthUserPrincipal principal, String assetClass, Long strategyId, UpdateExecutionRequest request) {
        String mode = request.mode().trim().toUpperCase(Locale.ROOT);
        if (MODE_OFF.equals(mode)) {
            return defaultOff();
        }
        if (MODE_PAPER.equals(mode)) {
            return buildPaper(principal, assetClass, strategyId, request);
        }
        if (MODE_LIVE.equals(mode)) {
            return buildLive(principal, assetClass, strategyId, request);
        }
        throw new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                "mode must be OFF, PAPER, or LIVE")
                .withMessageZh("mode 必须是 OFF、PAPER 或 LIVE");
    }

    public static Map<String, Object> defaultOff() {
        return Map.of("mode", MODE_OFF);
    }

    public static String requireInterval(String interval) {
        if (interval == null || !SUPPORTED_INTERVALS.contains(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval must be one of 1m, 5m, 15m, 1h, 4h, 1d, 1w, 1M, 1y")
                    .withMessageZh("interval 必须是 1m、5m、15m、1h、4h、1d、1w、1M、1y 之一");
        }
        return interval;
    }

    private Map<String, Object> buildPaper(
            AuthUserPrincipal principal, String assetClass, Long strategyId, UpdateExecutionRequest request) {
        if (request.accountPublicId() == null || request.accountPublicId().isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required for PAPER mode")
                    .withMessageZh("PAPER 下单环境必须提供 accountPublicId");
        }
        UUID accountPublicId = parseAccountPublicId(request.accountPublicId());
        Account account =
                accountRepository
                        .findByPublicIdAndUserId(accountPublicId, principal.getUserId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.VALIDATION_ERROR,
                                                HttpStatus.BAD_REQUEST,
                                                "Account not found or access denied")
                                                .withMessageZh("账户不存在或无权访问"));
        if (!account.getAssetClass().equals(assetClass)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Account assetClass must match strategy")
                    .withMessageZh("账户的 assetClass 必须与策略一致");
        }

        // qty 可选（§15.3：仓位计算接管手数，固定数量仅在显式提供时生效）；
        // 缺省时 execution_json 不写 qty 键，LIVE 分支复用本方法自然继承
        BigDecimal qty = null;
        if (request.qty() != null && !request.qty().isBlank()) {
            qty = parsePositiveQty(request.qty());
            validateQtyForAssetClass(assetClass, qty);
        }

        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", MODE_PAPER);
        execution.put("accountPublicId", account.getPublicId().toString());
        if (qty != null) {
            execution.put("qty", qty.stripTrailingZeros().toPlainString());
        }
        String maxNotionalRaw = request.maxNotional();
        if (maxNotionalRaw != null && !maxNotionalRaw.isBlank()) {
            BigDecimal maxNotional = parsePositiveDecimal(maxNotionalRaw, "maxNotional");
            execution.put("maxNotional", maxNotional.stripTrailingZeros().toPlainString());
        }
        String allocationRaw = request.allocationPublicId();
        if (allocationRaw != null && !allocationRaw.isBlank()) {
            UUID allocationId = parseUuid(allocationRaw, "allocationPublicId");
            StrategyAllocation allocation = allocationRepository
                    .findByPublicIdAndUserId(allocationId, principal.getUserId())
                    .orElseThrow(() -> new ApiException(
                            ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Allocation not found")
                            .withMessageZh("资金桶不存在"));
            if (!allocation.getAccountId().equals(account.getId())) {
                throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                        "allocation account mismatch").withMessageZh("资金桶与所选账户不一致");
            }
            if (strategyId != null && !allocation.getStrategyId().equals(strategyId)) {
                throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                        "allocation strategy mismatch").withMessageZh("资金桶属于其它策略");
            }
            if (!allocation.active()) {
                throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                        "allocation is not active").withMessageZh("资金桶已停用");
            }
            execution.put("allocationPublicId", allocationId.toString());
        }
        return execution;
    }

    private Map<String, Object> buildLive(
            AuthUserPrincipal principal, String assetClass, Long strategyId, UpdateExecutionRequest request) {
        Map<String, Object> base = buildPaper(principal, assetClass, strategyId, request);
        if (request.connectionPublicId() == null || request.connectionPublicId().isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "connectionPublicId is required for LIVE mode")
                    .withMessageZh("LIVE 下单环境必须提供 connectionPublicId");
        }
        UUID connectionPublicId;
        try {
            connectionPublicId = UUID.fromString(request.connectionPublicId().trim());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "connectionPublicId must be a UUID")
                    .withMessageZh("connectionPublicId 必须是 UUID");
        }
        Connection connection =
                connectionRepository
                        .findByPublicId(connectionPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.CONFLICT,
                                                HttpStatus.CONFLICT,
                                                "Exchange connection not found")
                                                .withMessageZh("交易所连接不存在"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Exchange connection access denied")
                    .withMessageZh("无权访问该交易所连接");
        }
        if (!"ACTIVE".equalsIgnoreCase(connection.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Exchange connection must be ACTIVE (verify first)")
                    .withMessageZh("交易所连接必须为 ACTIVE（请先完成验证）");
        }
        Map<String, Object> execution = new LinkedHashMap<>(base);
        execution.put("mode", MODE_LIVE);
        execution.put("connectionPublicId", connection.getPublicId().toString());
        return execution;
    }

    private static UUID parseUuid(String raw, String field) {
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST,
                    field + " must be a UUID").withMessageZh(field + " 必须是 UUID");
        }
    }

    private static UUID parseAccountPublicId(String raw) {
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId must be a UUID")
                    .withMessageZh("accountPublicId 必须是 UUID");
        }
    }

    private static BigDecimal parsePositiveDecimal(String raw, String field) {
        BigDecimal value;
        try {
            value = new BigDecimal(raw.trim());
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " must be a decimal string")
                    .withMessageZh(field + " 必须是十进制数字字符串");
        }
        if (value.signum() <= 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, field + " must be > 0")
                    .withMessageZh(field + " 必须 > 0");
        }
        return value;
    }

    private static BigDecimal parsePositiveQty(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "qty is required for PAPER mode")
                    .withMessageZh("PAPER 下单环境必须提供 qty");
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "qty must be > 0")
                        .withMessageZh("qty 必须 > 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "qty must be a decimal string")
                    .withMessageZh("qty 必须是十进制数字字符串");
        }
    }

    private static void validateQtyForAssetClass(String assetClass, BigDecimal qty) {
        if (!ASSET_CN_STOCK.equals(assetClass)) {
            return;
        }
        if (qty.stripTrailingZeros().scale() > 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "CN_STOCK qty must be a whole number of shares")
                    .withMessageZh("CN_STOCK 的 qty 必须是整数股");
        }
        BigDecimal lot = new BigDecimal(CN_STOCK_LOT);
        if (qty.remainder(lot).compareTo(BigDecimal.ZERO) != 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "CN_STOCK qty must be a multiple of 100")
                    .withMessageZh("CN_STOCK 的 qty 必须是 100 的整数倍");
        }
    }
}
