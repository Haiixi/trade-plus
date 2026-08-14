package com.tradepulse.strategy.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;

import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.exchange.domain.Connection;
import com.tradepulse.exchange.repo.ConnectionRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.dto.request.CreateStrategyRequest;
import com.tradepulse.strategy.dto.request.CreateStrategyVersionRequest;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.strategy.dto.response.SignalListResponse;
import com.tradepulse.strategy.dto.response.SignalResponse;
import com.tradepulse.strategy.dto.response.StrategyDetailResponse;
import com.tradepulse.strategy.dto.response.StrategyListResponse;
import com.tradepulse.strategy.dto.response.StrategySummaryResponse;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.strategy.support.StrategyNotifyPublisher;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class StrategyService {

    private static final Set<String> SUPPORTED_INTERVALS =
            Set.of("1d", "1w", "1M", "1y", "1h");
    private static final String DIALECT_PYTHON = "PYTHON";
    private static final String STATUS_ACTIVE = "ACTIVE";
    private static final String STATUS_PAUSED = "PAUSED";
    private static final String STATUS_ERROR = "ERROR";
    private static final String MODE_OFF = "OFF";
    private static final String MODE_PAPER = "PAPER";
    private static final String MODE_LIVE = "LIVE";
    private static final String ASSET_CN_STOCK = "CN_STOCK";
    private static final int CN_STOCK_LOT = 100;
    private static final String TRANSPILE_OK = "OK";
    private static final String TRANSPILE_FAILED = "FAILED";
    private static final int DEFAULT_SIGNAL_LIMIT = 100;
    private static final int MAX_SIGNAL_LIMIT = 500;

    private final StrategyRepository strategyRepository;
    private final StrategyVersionRepository strategyVersionRepository;
    private final SignalRepository signalRepository;
    private final InstrumentRepository instrumentRepository;
    private final AccountRepository accountRepository;
    private final ConnectionRepository connectionRepository;
    private final PythonSyntaxValidator pythonSyntaxValidator;
    private final StrategyNotifyPublisher strategyNotifyPublisher;
    private final TransactionTemplate transactionTemplate;

    public StrategyDetailResponse create(
            AuthUserPrincipal principal, CreateStrategyRequest request) {
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(request.instrumentId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found"));

        AssetClass requestedAssetClass = parseAssetClass(request.assetClass());
        if (instrument.getAssetClass() != requestedAssetClass) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must match instrument");
        }

        String interval = requireInterval(request.interval());
        String dialect = request.dialect().trim().toUpperCase(Locale.ROOT);

        String status;
        String transpileStatus;
        String errorMessage;
        if (DIALECT_PYTHON.equals(dialect)) {
            Optional<String> syntaxError = pythonSyntaxValidator.validate(request.sourceText());
            if (syntaxError.isEmpty()) {
                status = STATUS_ACTIVE;
                transpileStatus = TRANSPILE_OK;
                errorMessage = null;
            } else {
                status = STATUS_ERROR;
                transpileStatus = TRANSPILE_FAILED;
                errorMessage = syntaxError.get();
            }
        } else {
            status = STATUS_ERROR;
            transpileStatus = TRANSPILE_FAILED;
            errorMessage = dialect + " not implemented";
        }

        return persistCreate(
                principal,
                request,
                instrument,
                requestedAssetClass,
                interval,
                dialect,
                status,
                transpileStatus,
                errorMessage);
    }

    private StrategyDetailResponse persistCreate(
            AuthUserPrincipal principal,
            CreateStrategyRequest request,
            Instrument instrument,
            AssetClass requestedAssetClass,
            String interval,
            String dialect,
            String status,
            String transpileStatus,
            String errorMessage) {
        return transactionTemplate.execute(
                ignored -> {
                    Instant now = Instant.now();
                    Strategy strategy =
                            new Strategy(
                                    UUID.randomUUID(),
                                    principal.getUserId(),
                                    request.name().trim(),
                                    requestedAssetClass.name(),
                                    instrument.getInstrumentId(),
                                    interval,
                                    status,
                                    0,
                                    errorMessage,
                                    now,
                                    now);
                    strategy.setExecutionJson(defaultExecutionOff());
                    strategyRepository.save(strategy);

                    StrategyVersion version =
                            new StrategyVersion(
                                    strategy,
                                    1,
                                    dialect,
                                    request.sourceText(),
                                    transpileStatus,
                                    errorMessage,
                                    now);
                    strategyVersionRepository.save(version);

                    strategyNotifyPublisher.publish(
                            strategy.getPublicId(), strategy.getStatus());
                    return StrategyDetailResponse.from(strategy, version);
                });
    }

    @Transactional(readOnly = true)
    public StrategyListResponse list(AuthUserPrincipal principal) {
        List<StrategySummaryResponse> items =
                strategyRepository.findByUserIdOrderByUpdatedAtDesc(principal.getUserId()).stream()
                        .map(
                                strategy -> {
                                    StrategyVersion latest =
                                            strategyVersionRepository
                                                    .findTopByStrategyIdOrderByVersionNoDesc(
                                                            strategy.getId())
                                                    .orElseThrow(
                                                            () ->
                                                                    new ApiException(
                                                                            ErrorCode.NOT_FOUND,
                                                                            HttpStatus.NOT_FOUND,
                                                                            "Strategy version not found"));
                                    return StrategySummaryResponse.from(strategy, latest);
                                })
                        .toList();
        return new StrategyListResponse(items);
    }

    @Transactional(readOnly = true)
    public StrategyDetailResponse get(AuthUserPrincipal principal, String publicId) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        StrategyVersion latest = requireLatestVersion(strategy.getId());
        return StrategyDetailResponse.from(strategy, latest);
    }

    @Transactional
    public StrategyDetailResponse pause(AuthUserPrincipal principal, String publicId) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        if (!STATUS_ACTIVE.equals(strategy.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Strategy can only be paused when ACTIVE");
        }
        strategy.setStatus(STATUS_PAUSED);
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return StrategyDetailResponse.from(strategy, requireLatestVersion(strategy.getId()));
    }

    @Transactional
    public StrategyDetailResponse resume(AuthUserPrincipal principal, String publicId) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        String status = strategy.getStatus();
        if (!STATUS_PAUSED.equals(status) && !STATUS_ERROR.equals(status)) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Strategy can only be resumed when PAUSED or ERROR");
        }
        StrategyVersion latest = requireLatestVersion(strategy.getId());
        if (!DIALECT_PYTHON.equalsIgnoreCase(latest.getDialect())
                || !TRANSPILE_OK.equals(latest.getTranspileStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Only PYTHON strategies with transpileStatus=OK can be resumed");
        }
        strategy.setStatus(STATUS_ACTIVE);
        strategy.setErrorCount(0);
        strategy.setLastError(null);
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return StrategyDetailResponse.from(strategy, latest);
    }

    @Transactional
    public StrategyDetailResponse addVersion(
            AuthUserPrincipal principal, String publicId, CreateStrategyVersionRequest request) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        StrategyVersion latest = requireLatestVersion(strategy.getId());
        String dialect = latest.getDialect();
        String source = request.sourceText();

        String transpileStatus;
        String transpileError;
        String nextStatus = strategy.getStatus();
        String lastError = strategy.getLastError();
        int errorCount = strategy.getErrorCount();

        if (DIALECT_PYTHON.equalsIgnoreCase(dialect)) {
            Optional<String> syntaxError = pythonSyntaxValidator.validate(source);
            if (syntaxError.isEmpty()) {
                transpileStatus = TRANSPILE_OK;
                transpileError = null;
                lastError = null;
                if (STATUS_ERROR.equals(strategy.getStatus())) {
                    nextStatus = STATUS_ACTIVE;
                    errorCount = 0;
                }
            } else {
                transpileStatus = TRANSPILE_FAILED;
                transpileError = syntaxError.get();
                nextStatus = STATUS_ERROR;
                lastError = syntaxError.get();
            }
        } else {
            transpileStatus = TRANSPILE_FAILED;
            transpileError = dialect + " not implemented";
            nextStatus = STATUS_ERROR;
            lastError = transpileError;
        }

        Instant now = Instant.now();
        StrategyVersion version =
                new StrategyVersion(
                        strategy,
                        latest.getVersionNo() + 1,
                        dialect,
                        source,
                        transpileStatus,
                        transpileError,
                        now);
        strategyVersionRepository.save(version);
        strategy.setStatus(nextStatus);
        strategy.setLastError(lastError);
        strategy.setErrorCount(errorCount);
        strategy.setUpdatedAt(now);
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return StrategyDetailResponse.from(strategy, version);
    }

    @Transactional
    public StrategyDetailResponse updateExecution(
            AuthUserPrincipal principal, String publicId, UpdateExecutionRequest request) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        String mode = request.mode().trim().toUpperCase(Locale.ROOT);

        Map<String, Object> executionJson;
        if (MODE_OFF.equals(mode)) {
            executionJson = defaultExecutionOff();
        } else if (MODE_PAPER.equals(mode)) {
            executionJson = buildPaperExecution(principal, strategy, request);
        } else if (MODE_LIVE.equals(mode)) {
            executionJson = buildLiveExecution(principal, strategy, request);
        } else {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "mode must be OFF, PAPER, or LIVE");
        }

        strategy.setExecutionJson(executionJson);
        strategy.setUpdatedAt(Instant.now());
        strategyRepository.save(strategy);
        strategyNotifyPublisher.publish(strategy.getPublicId(), strategy.getStatus());
        return StrategyDetailResponse.from(strategy, requireLatestVersion(strategy.getId()));
    }

    @Transactional(readOnly = true)
    public SignalListResponse listSignals(
            AuthUserPrincipal principal, String publicId, Integer limit) {
        Strategy strategy = requireAccessibleStrategy(principal.getUserId(), publicId);
        int pageSize = normalizeLimit(limit);
        List<SignalResponse> items =
                signalRepository
                        .findByStrategyIdOrderByBarTimeDesc(
                                strategy.getId(), PageRequest.of(0, pageSize))
                        .stream()
                        .map(signal -> SignalResponse.from(signal, strategy.getPublicId()))
                        .toList();
        return new SignalListResponse(items);
    }

    private Strategy requireAccessibleStrategy(Long userId, String publicIdRaw) {
        UUID publicId = parsePublicId(publicIdRaw);
        Strategy strategy =
                strategyRepository
                        .findByPublicId(publicId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Strategy not found"));
        if (!strategy.getUserId().equals(userId)) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Strategy access denied");
        }
        return strategy;
    }

    private StrategyVersion requireLatestVersion(Long strategyId) {
        return strategyVersionRepository
                .findTopByStrategyIdOrderByVersionNoDesc(strategyId)
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Strategy version not found"));
    }

    private static UUID parsePublicId(String publicId) {
        try {
            return UUID.fromString(publicId);
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Strategy not found");
        }
    }

    private static AssetClass parseAssetClass(String assetClass) {
        try {
            return AssetClass.valueOf(assetClass.trim().toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "assetClass must be CN_STOCK or CRYPTO");
        }
    }

    private static String requireInterval(String interval) {
        if (interval == null || !SUPPORTED_INTERVALS.contains(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval must be one of 1d, 1w, 1M, 1y, 1h");
        }
        return interval;
    }

    private static int normalizeLimit(Integer limit) {
        if (limit == null) {
            return DEFAULT_SIGNAL_LIMIT;
        }
        if (limit < 1) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "limit must be >= 1");
        }
        return Math.min(limit, MAX_SIGNAL_LIMIT);
    }

    private Map<String, Object> buildPaperExecution(
            AuthUserPrincipal principal, Strategy strategy, UpdateExecutionRequest request) {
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
        if (!account.getAssetClass().equals(strategy.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Account assetClass must match strategy");
        }

        BigDecimal qty = parsePositiveQty(request.qty());
        validateQtyForAssetClass(strategy.getAssetClass(), qty);

        Map<String, Object> execution = new LinkedHashMap<>();
        execution.put("mode", MODE_PAPER);
        execution.put("accountPublicId", account.getPublicId().toString());
        execution.put("qty", qty.stripTrailingZeros().toPlainString());
        return execution;
    }

    private Map<String, Object> buildLiveExecution(
            AuthUserPrincipal principal, Strategy strategy, UpdateExecutionRequest request) {
        Map<String, Object> base = buildPaperExecution(principal, strategy, request);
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

    private static Map<String, Object> defaultExecutionOff() {
        return Map.of("mode", MODE_OFF);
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
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "qty must be > 0");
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
