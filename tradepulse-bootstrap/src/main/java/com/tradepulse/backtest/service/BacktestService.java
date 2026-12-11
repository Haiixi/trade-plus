package com.tradepulse.backtest.service;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.domain.BacktestEquityPoint;
import com.tradepulse.backtest.domain.BacktestJob;
import com.tradepulse.backtest.domain.BacktestResult;
import com.tradepulse.backtest.dto.request.CompareBacktestsRequest;
import com.tradepulse.backtest.dto.request.CreateBacktestRequest;
import com.tradepulse.backtest.dto.response.BacktestComparisonResponse;
import com.tradepulse.backtest.dto.response.BacktestJobListResponse;
import com.tradepulse.backtest.dto.response.BacktestJobResponse;
import com.tradepulse.backtest.dto.response.BacktestResultResponse;
import com.tradepulse.backtest.dto.response.EquityListResponse;
import com.tradepulse.backtest.dto.response.EquityPointResponse;
import com.tradepulse.backtest.repo.BacktestEquityPointRepository;
import com.tradepulse.backtest.repo.BacktestJobRepository;
import com.tradepulse.backtest.repo.BacktestResultRepository;
import com.tradepulse.backtest.support.BacktestNotifyPublisher;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.strategy.repo.StrategyVersionRepository;
import com.tradepulse.strategy.service.PlatformStrategySeeder;
import com.tradepulse.strategy.support.ExecutionConfigFactory;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.subscription.repo.StrategySubscriptionRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class BacktestService {

    private static final String STATUS_PENDING = "PENDING";
    private static final String STATUS_RUNNING = "RUNNING";
    private static final String STATUS_CANCELLED = "CANCELLED";
    private static final String STATUS_ACTIVE = "ACTIVE";
    private static final String TRANSPILE_OK = "OK";
    private static final BigDecimal DEFAULT_CASH = new BigDecimal("10000");
    private static final int DEFAULT_EQUITY_LIMIT = 1000;
    private static final int MAX_EQUITY_LIMIT = 5000;

    private final BacktestJobRepository jobRepository;
    private final BacktestResultRepository resultRepository;
    private final BacktestEquityPointRepository equityPointRepository;
    private final StrategyRepository strategyRepository;
    private final StrategyVersionRepository strategyVersionRepository;
    private final StrategySubscriptionRepository subscriptionRepository;
    private final InstrumentRepository instrumentRepository;
    private final BacktestNotifyPublisher notifyPublisher;

    @Transactional
    public BacktestJobResponse create(AuthUserPrincipal principal, CreateBacktestRequest request) {
        UUID strategyPublicId = parseUuid(request.strategyPublicId(), "strategyPublicId");
        Strategy strategy =
                strategyRepository
                        .findByPublicId(strategyPublicId)
                        .filter(item -> item.isPlatform()
                                || principal.getUserId().equals(item.getUserId()))
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Strategy not found")
                                                .withMessageZh("策略不存在"));

        StrategyVersion version =
                strategyVersionRepository
                        .findTopByStrategyIdOrderByVersionNoDesc(strategy.getId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.CONFLICT,
                                                HttpStatus.CONFLICT,
                                                "Strategy has no version")
                                                .withMessageZh("策略还没有版本"));

        if (!STATUS_ACTIVE.equals(strategy.getStatus())
                || !TRANSPILE_OK.equals(version.getTranspileStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Strategy must be ACTIVE with transpileStatus=OK")
                    .withMessageZh("策略必须为 ACTIVE 且 transpileStatus=OK");
        }

        if (request.startTime() == null || request.endTime() == null) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "startTime and endTime are required")
                    .withMessageZh("必须提供 startTime 和 endTime");
        }
        if (request.startTime().isAfter(request.endTime())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "startTime must be <= endTime")
                    .withMessageZh("startTime 必须 <= endTime");
        }

        Binding binding = resolveBinding(principal, strategy, request);

        BigDecimal cash = parseCash(request.initialCash());
        boolean allowGaps = Boolean.TRUE.equals(request.allowGaps());
        boolean followLive = Boolean.TRUE.equals(request.followLive());
        Instant now = Instant.now();
        String paramsHash =
                computeParamsHash(
                        version.getId(),
                        binding.interval(),
                        request.startTime(),
                        request.endTime(),
                        cash,
                        allowGaps,
                        followLive);

        BacktestJob job =
                new BacktestJob(
                        UUID.randomUUID(),
                        principal.getUserId(),
                        strategy.getId(),
                        binding.instrumentId(),
                        binding.interval(),
                        request.startTime(),
                        request.endTime(),
                        cash,
                        allowGaps,
                        followLive,
                        STATUS_PENDING,
                        paramsHash,
                        now,
                        now);
        jobRepository.save(job);
        notifyPublisher.publishCreated(job.getPublicId());
        return toResponse(job, strategy.getPublicId());
    }

    /**
     * B42：同一标的/周期/区间一次创建三组对照回测（纯趋势 / 纯 SMC / 趋势+SMC）。
     * 平台基线是只读策略，回测只读执行，不产生交易。
     */
    @Transactional
    public BacktestComparisonResponse createComparison(
            AuthUserPrincipal principal, CompareBacktestsRequest request) {
        List<String> keys = List.of(
                PlatformStrategySeeder.PURE_TREND_BUILTIN_KEY,
                PlatformStrategySeeder.PURE_SMC_BUILTIN_KEY,
                PlatformStrategySeeder.TREND_SMC_BUILTIN_KEY);
        List<BacktestJobResponse> jobs = new java.util.ArrayList<>();
        for (String key : keys) {
            Strategy strategy = strategyRepository
                    .findByBuiltinKey(key)
                    .orElseThrow(() -> new ApiException(
                            ErrorCode.CONFLICT,
                            HttpStatus.CONFLICT,
                            "Platform baseline missing: " + key)
                            .withMessageZh("平台基线策略未 seed：" + key));
            jobs.add(create(principal, new CreateBacktestRequest(
                    strategy.getPublicId().toString(),
                    request.startTime(),
                    request.endTime(),
                    request.initialCash(),
                    request.allowGaps(),
                    false,
                    request.instrumentId(),
                    request.interval(),
                    null)));
        }
        return new BacktestComparisonResponse(jobs);
    }

    @Transactional(readOnly = true)
    public BacktestJobListResponse list(AuthUserPrincipal principal, String status) {
        List<BacktestJob> jobs;
        if (status == null || status.isBlank()) {
            jobs = jobRepository.findByUserIdOrderByCreatedAtDesc(principal.getUserId());
        } else {
            jobs =
                    jobRepository.findByUserIdAndStatusOrderByCreatedAtDesc(
                            principal.getUserId(), status.trim().toUpperCase(Locale.ROOT));
        }
        List<BacktestJobResponse> items =
                jobs.stream()
                        .map(
                                j -> {
                                    UUID strategyPublicId =
                                            strategyRepository
                                                    .findById(j.getStrategyId())
                                                    .map(Strategy::getPublicId)
                                                    .orElse(null);
                                    return toResponse(j, strategyPublicId);
                                })
                        .toList();
        return new BacktestJobListResponse(items);
    }

    @Transactional(readOnly = true)
    public BacktestJobResponse get(AuthUserPrincipal principal, String publicId) {
        BacktestJob job = requireOwnedJob(principal, publicId);
        UUID strategyPublicId =
                strategyRepository
                        .findById(job.getStrategyId())
                        .map(Strategy::getPublicId)
                        .orElse(null);
        return toResponse(job, strategyPublicId);
    }

    @Transactional
    public BacktestJobResponse cancel(AuthUserPrincipal principal, String publicId) {
        BacktestJob job = requireOwnedJob(principal, publicId);
        if (!STATUS_PENDING.equals(job.getStatus()) && !STATUS_RUNNING.equals(job.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Only PENDING or RUNNING jobs can be cancelled")
                    .withMessageZh("只有 PENDING 或 RUNNING 状态的任务可以取消");
        }
        job.setStatus(STATUS_CANCELLED);
        job.setUpdatedAt(Instant.now());
        UUID strategyPublicId =
                strategyRepository
                        .findById(job.getStrategyId())
                        .map(Strategy::getPublicId)
                        .orElse(null);
        return toResponse(job, strategyPublicId);
    }

    @Transactional(readOnly = true)
    public BacktestResultResponse getResult(AuthUserPrincipal principal, String publicId) {
        BacktestJob job = requireOwnedJob(principal, publicId);
        BacktestResult result =
                resultRepository
                        .findByJobId(job.getId())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Backtest result not available yet")
                                                .withMessageZh("回测结果尚不可用"));
        return new BacktestResultResponse(
                decimalString(result.getEquity()),
                decimalString(result.getPnl()),
                decimalString(result.getMaxDrawdown()),
                result.getTradeCount(),
                result.getWinCount(),
                result.getClosedTrades(),
                winRate(result.getWinCount(), result.getClosedTrades()),
                result.getGaps(),
                result.getUpdatedAt(),
                result.getSignalCount(),
                result.getSkippedSignals(),
                result.getRejectionCount(),
                decimalString(result.getRejectionRate()),
                decimalString(result.getAverageR()),
                decimalString(result.getExpectancy()),
                decimalString(result.getTotalR()),
                decimalString(result.getProfitFactor()),
                result.getClosedPnls());
    }

    private static String winRate(int winCount, int closedTrades) {
        if (closedTrades <= 0) {
            return null;
        }
        return BigDecimal.valueOf(winCount)
                .divide(BigDecimal.valueOf(closedTrades), 4, RoundingMode.HALF_UP)
                .stripTrailingZeros()
                .toPlainString();
    }

    @Transactional(readOnly = true)
    public EquityListResponse listEquity(
            AuthUserPrincipal principal,
            String publicId,
            Instant from,
            Instant to,
            Integer limit) {
        BacktestJob job = requireOwnedJob(principal, publicId);
        int size = limit == null ? DEFAULT_EQUITY_LIMIT : Math.min(Math.max(limit, 1), MAX_EQUITY_LIMIT);
        PageRequest page = PageRequest.of(0, size);
        Long jobId = job.getId();
        List<BacktestEquityPoint> points;
        if (from != null && to != null) {
            points =
                    equityPointRepository
                            .findByJobIdAndTsGreaterThanEqualAndTsLessThanEqualOrderByTsAsc(
                                    jobId, from, to, page);
        } else if (from != null) {
            points =
                    equityPointRepository.findByJobIdAndTsGreaterThanEqualOrderByTsAsc(
                            jobId, from, page);
        } else if (to != null) {
            points =
                    equityPointRepository.findByJobIdAndTsLessThanEqualOrderByTsAsc(
                            jobId, to, page);
        } else {
            points = equityPointRepository.findByJobIdOrderByTsAsc(jobId, page);
        }
        return new EquityListResponse(
                points.stream()
                        .map(p -> new EquityPointResponse(p.getTs(), decimalString(p.getEquity())))
                        .toList());
    }

    private Binding resolveBinding(
            AuthUserPrincipal principal, Strategy strategy, CreateBacktestRequest request) {
        if (request.subscriptionPublicId() != null && !request.subscriptionPublicId().isBlank()) {
            UUID subscriptionPublicId = parseUuid(request.subscriptionPublicId(), "subscriptionPublicId");
            StrategySubscription subscription =
                    subscriptionRepository
                            .findByPublicId(subscriptionPublicId)
                            .orElseThrow(
                                    () ->
                                            new ApiException(
                                                    ErrorCode.NOT_FOUND,
                                                    HttpStatus.NOT_FOUND,
                                                    "Subscription not found")
                                                    .withMessageZh("订阅不存在"));
            if (!subscription.getUserId().equals(principal.getUserId())
                    || !subscription.getStrategyId().equals(strategy.getId())) {
                throw new ApiException(
                        ErrorCode.FORBIDDEN,
                        HttpStatus.FORBIDDEN,
                        "Subscription access denied")
                        .withMessageZh("无权访问该订阅");
            }
            return new Binding(subscription.getInstrumentId(), subscription.getBarInterval());
        }
        if (request.instrumentId() == null
                || request.instrumentId().isBlank()
                || request.interval() == null
                || request.interval().isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentId and interval are required (or subscriptionPublicId)")
                    .withMessageZh("必须提供 instrumentId 与 interval（或提供 subscriptionPublicId）");
        }
        String interval = ExecutionConfigFactory.requireInterval(request.interval());
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(request.instrumentId().trim())
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found")
                                                .withMessageZh("标的不存在"));
        if (!instrument.getAssetClass().name().equals(strategy.getAssetClass())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrument assetClass must match strategy")
                    .withMessageZh("标的的 assetClass 必须与策略一致");
        }
        return new Binding(instrument.getInstrumentId(), interval);
    }

    private record Binding(String instrumentId, String interval) {}

    private BacktestJob requireOwnedJob(AuthUserPrincipal principal, String publicId) {
        UUID id = parseUuid(publicId, "publicId");
        return jobRepository
                .findByPublicIdAndUserId(id, principal.getUserId())
                .orElseThrow(
                        () ->
                                new ApiException(
                                        ErrorCode.NOT_FOUND,
                                        HttpStatus.NOT_FOUND,
                                        "Backtest job not found")
                                        .withMessageZh("回测任务不存在"));
    }

    private static BacktestJobResponse toResponse(BacktestJob job, UUID strategyPublicId) {
        return new BacktestJobResponse(
                job.getPublicId(),
                strategyPublicId,
                job.getInstrumentId(),
                job.getBarInterval(),
                job.getStartTime(),
                job.getEndTime(),
                decimalString(job.getInitialCash()),
                job.isAllowGaps(),
                job.isFollowLive(),
                job.getStatus(),
                job.getParamsHash(),
                job.getDataAsOf(),
                job.getBarCount(),
                job.getErrorMessage(),
                job.getCreatedAt(),
                job.getUpdatedAt());
    }

    private static BigDecimal parseCash(String raw) {
        if (raw == null || raw.isBlank()) {
            return DEFAULT_CASH;
        }
        try {
            BigDecimal value = new BigDecimal(raw.trim());
            if (value.compareTo(BigDecimal.ZERO) <= 0) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "initialCash must be > 0")
                        .withMessageZh("initialCash 必须 > 0");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "initialCash must be a decimal string")
                    .withMessageZh("initialCash 必须是十进制数字字符串");
        }
    }

    private static UUID parseUuid(String raw, String field) {
        try {
            return UUID.fromString(raw.trim());
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    field + " must be a UUID")
                    .withMessageZh(field + " 必须是 UUID");
        }
    }

    private static String decimalString(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    static String computeParamsHash(
            Long versionId,
            String interval,
            Instant start,
            Instant end,
            BigDecimal cash,
            boolean allowGaps,
            boolean followLive) {
        String canonical =
                versionId
                        + "|"
                        + interval
                        + "|"
                        + start
                        + "|"
                        + end
                        + "|"
                        + cash.toPlainString()
                        + "|"
                        + allowGaps
                        + "|"
                        + followLive;
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] hash = digest.digest(canonical.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(hash);
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException(ex);
        }
    }
}
