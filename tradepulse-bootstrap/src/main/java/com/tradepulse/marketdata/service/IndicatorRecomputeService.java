package com.tradepulse.marketdata.service;

import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.IndicatorRecomputeJob;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.dto.request.RecomputeRequest;
import com.tradepulse.marketdata.dto.response.RecomputeJobListResponse;
import com.tradepulse.marketdata.dto.response.RecomputeJobResponse;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.job.IndicatorRecomputeWorker;
import com.tradepulse.marketdata.repo.IndicatorRecomputeJobRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class IndicatorRecomputeService {

    public static final String STATUS_PENDING = "PENDING";
    public static final String STATUS_RUNNING = "RUNNING";
    public static final String STATUS_SUCCEEDED = "SUCCEEDED";
    public static final String STATUS_FAILED = "FAILED";
    public static final String STATUS_CANCELLED = "CANCELLED";

    private static final List<String> DEFAULT_INTERVALS = List.of("1d", "1w", "1M", "1y");

    private final IndicatorRecomputeJobRepository jobRepository;
    private final InstrumentRepository instrumentRepository;
    private final IndicatorRecomputeWorker worker;

    @Value("${tradepulse.marketdata.recompute.stale-running-timeout:10m}")
    private Duration staleRunningTimeout = Duration.ofMinutes(10);

    @Transactional
    public String enqueue(Long userId, RecomputeRequest request) {
        reapStaleRunningJobs();
        if (jobRepository.existsByStatus(STATUS_RUNNING)) {
            throw new ApiException(
                    ErrorCode.RECOMPUTE_IN_PROGRESS,
                    HttpStatus.CONFLICT,
                    "An indicator recompute job is already running")
                    .withMessageZh("已有指标重算任务正在运行");
        }

        List<String> instrumentIds = resolveInstrumentIds(request);
        List<String> intervals = resolveIntervals(request);
        Set<IndicatorType> indicators = resolveIndicators(request);

        if (instrumentIds.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "No instruments match recompute scope")
                    .withMessageZh("没有品种匹配重算范围");
        }

        Map<String, Object> scope = new LinkedHashMap<>();
        if (request != null && request.assetClass() != null) {
            scope.put("assetClass", request.assetClass().name());
        }
        scope.put("instrumentIds", instrumentIds);
        scope.put("intervals", intervals);
        scope.put("indicators", indicators.stream().map(Enum::name).toList());

        int progressTotal = instrumentIds.size() * intervals.size();
        String jobId = UUID.randomUUID().toString();
        IndicatorRecomputeJob job =
                new IndicatorRecomputeJob(
                        jobId,
                        userId,
                        scope,
                        STATUS_PENDING,
                        0,
                        progressTotal,
                        Instant.now());
        jobRepository.save(job);

        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(
                    new TransactionSynchronization() {
                        @Override
                        public void afterCommit() {
                            worker.processAsync(jobId);
                        }
                    });
        } else {
            worker.processAsync(jobId);
        }
        return jobId;
    }

    @Transactional(readOnly = true)
    public RecomputeJobListResponse listJobs(Long userId) {
        List<RecomputeJobResponse> items =
                jobRepository.findByRequestedByOrderByCreatedAtDesc(userId).stream()
                        .limit(50)
                        .map(IndicatorRecomputeService::toResponse)
                        .toList();
        return new RecomputeJobListResponse(items);
    }

    @Transactional(readOnly = true)
    public RecomputeJobResponse getJob(Long userId, String jobId) {
        return toResponse(requireOwnedJob(userId, jobId));
    }

    @Transactional
    public RecomputeJobResponse cancel(Long userId, String jobId) {
        IndicatorRecomputeJob job = requireOwnedJob(userId, jobId);
        if (!STATUS_PENDING.equals(job.getStatus()) && !STATUS_RUNNING.equals(job.getStatus())) {
            throw new ApiException(
                    ErrorCode.CONFLICT,
                    HttpStatus.CONFLICT,
                    "Only PENDING or RUNNING jobs can be cancelled")
                    .withMessageZh("只能取消 PENDING 或 RUNNING 状态的任务");
        }
        job.setStatus(STATUS_CANCELLED);
        job.setFinishedAt(Instant.now());
        return toResponse(job);
    }

    /** Frees the global RUNNING slot when a worker died mid-job; reaped jobs are FAILED. */
    private void reapStaleRunningJobs() {
        jobRepository.reapStaleRunning(
                Instant.now().minus(staleRunningTimeout),
                "reaped: RUNNING job heartbeat exceeded "
                        + staleRunningTimeout
                        + " (worker crash or stalled unit)");
    }

    private IndicatorRecomputeJob requireOwnedJob(Long userId, String jobId) {
        IndicatorRecomputeJob job =
                jobRepository
                        .findByJobId(jobId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Recompute job not found")
                                                .withMessageZh("重算任务不存在"));
        if (!job.getRequestedBy().equals(userId)) {
            throw new ApiException(
                    ErrorCode.FORBIDDEN, HttpStatus.FORBIDDEN, "Not your recompute job")
                    .withMessageZh("不是你的重算任务");
        }
        return job;
    }

    private List<String> resolveInstrumentIds(RecomputeRequest request) {
        if (request != null
                && request.instrumentIds() != null
                && !request.instrumentIds().isEmpty()) {
            List<String> requested =
                    request.instrumentIds().stream()
                            .filter(id -> id != null && !id.isBlank())
                            .map(String::trim)
                            .distinct()
                            .toList();
            return instrumentRepository.findByInstrumentIdInOrderBySymbolAsc(requested).stream()
                    .map(Instrument::getInstrumentId)
                    .toList();
        }

        AssetClass assetClass = request == null ? null : request.assetClass();
        List<Instrument> instruments =
                assetClass == null
                        ? instrumentRepository.findByStatusOrderBySymbolAsc("ACTIVE")
                        : instrumentRepository.findByAssetClassAndStatusOrderBySymbolAsc(
                                assetClass, "ACTIVE");
        return instruments.stream().map(Instrument::getInstrumentId).toList();
    }

    private List<String> resolveIntervals(RecomputeRequest request) {
        if (request == null || request.intervals() == null || request.intervals().isEmpty()) {
            return DEFAULT_INTERVALS;
        }
        LinkedHashSet<String> resolved = new LinkedHashSet<>();
        for (String interval : request.intervals()) {
            if (interval == null || interval.isBlank()) {
                continue;
            }
            resolved.add(Intervals.requireSupported(interval.trim()));
        }
        if (resolved.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "intervals must not be empty")
                    .withMessageZh("intervals 不能为空");
        }
        return new ArrayList<>(resolved);
    }

    private Set<IndicatorType> resolveIndicators(RecomputeRequest request) {
        if (request == null || request.indicators() == null || request.indicators().isEmpty()) {
            return EnumSet.allOf(IndicatorType.class);
        }
        Set<IndicatorType> types = EnumSet.noneOf(IndicatorType.class);
        for (String raw : request.indicators()) {
            if (raw == null || raw.isBlank()) {
                continue;
            }
            IndicatorType resolved = IndicatorService.resolveIndicatorToken(raw);
            if (resolved == null) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "Unknown indicator: " + raw)
                        .withMessageZh("未知指标：" + raw);
            }
            types.add(resolved);
        }
        if (types.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty")
                    .withMessageZh("indicators 不能为空");
        }
        return types;
    }

    static RecomputeJobResponse toResponse(IndicatorRecomputeJob job) {
        return new RecomputeJobResponse(
                job.getJobId(),
                job.getStatus(),
                job.getProgressDone(),
                job.getProgressTotal(),
                job.getErrorMessage(),
                job.getCreatedAt(),
                job.getStartedAt(),
                job.getFinishedAt());
    }
}
