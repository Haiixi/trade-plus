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
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Component
@RequiredArgsConstructor
public class ExecutionConfigFactory {

    public static final Set<String> SUPPORTED_INTERVALS =
            Set.of("1d", "1w", "1M", "1y", "1h");

    private static final String MODE_OFF = "OFF";
    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String ASSET_CN_STOCK = "CN_STOCK";
    private static final int CN_STOCK_LOT = 100;

    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;

    public Map<String, Object> fromRequest(
            AuthUserPrincipal principal, String assetClass, UpdateExecutionRequest request) {
        String mode = request.mode().trim().toUpperCase(Locale.ROOT);
        if (MODE_OFF.equals(mode)) {
            return defaultOff();
        }
        if (MODE_PAPER.equals(mode)) {
            return buildPaper(principal, assetClass, request);
        }
        if (MODE_LIVE.equals(mode)) {
            return buildLive(principal, assetClass, request);
        }
        throw new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                "mode must be OFF, PAPER, or LIVE");
    }

    public static Map<String, Object> defaultOff() {
        return Map.of("mode", MODE_OFF);
    }

    public static String requireInterval(String interval) {
        if (interval == null || !SUPPORTED_INTERVALS.contains(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval must be one of 1d, 1w, 1M, 1y, 1h");
        }
        return interval;
    }

    private Map<String, Object> buildPaper(
            AuthUserPrincipal principal, String assetClass, UpdateExecutionRequest request) {
        if (request.accountPublicId() == null || request.accountPublicId().isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId is required for PAPER mode");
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
                                                "Account not found or access denied"));
        if (!account.getAssetClass().equals(assetClass)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Account assetClass must match strategy");
        }

        BigDecimal qty = parsePositiveQty(request.qty());
        validateQtyForAssetClass(assetClass, qty);

        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", MODE_PAPER);
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("qty", qty.stripTrailingZeros().toPlainString());
        return execution;
    }

    private Map<String, Object> buildLive(
            AuthUserPrincipal principal, String assetClass, UpdateExecutionRequest request) {
        Map<String, Object> base = buildPaper(principal, assetClass, request);
        if (request.connectionPublicId() == null || request.connectionPublicId().isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "connectionPublicId is required for LIVE mode");
        }
        UUID connectionPublicId;
        try {
            connectionPublicId = UUID.fromString(request.connectionPublicId().trim());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "connectionPublicId must be a UUID");
        }
        Connection connection =
                connectionRepository
                        .findByPublicId(connectionPublicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.CONFLICT,
                                                HttpStatus.CONFLICT,
                                                "Exchange connection not found"));
        if (!connection.getUserId().equals(principal.getUserId())) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Exchange connection access denied");
        }
        if (!"ACTIVE".equalsIgnoreCase(connection.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Exchange connection must be ACTIVE (verify first)");
        }
        Map<String, Object> execution = new LinkedHashMap<>(base);
        execution.put("mode", MODE_LIVE);
        execution.put("connectionPublicId", connection.getPublicId().toString());
        return execution;
    }

    private static UUID parseAccountPublicId(String raw) {
        try {
            return UUID.fromString(raw.trim());
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "accountPublicId must be a UUID");
        }
    }

    private static BigDecimal parsePositiveQty(String raw) {
        if (raw == null || raw.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "qty is required for PAPER mode");
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "qty must be > 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "qty must be a decimal string");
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
                    "CN_STOCK qty must be a whole number of shares");
        }
        BigDecimal lot = new BigDecimal(CN_STOCK_LOT);
        if (qty.remainder(lot).compareTo(BigDecimal.ZERO) != 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "CN_STOCK qty must be a multiple of 100");
        }
    }
}
