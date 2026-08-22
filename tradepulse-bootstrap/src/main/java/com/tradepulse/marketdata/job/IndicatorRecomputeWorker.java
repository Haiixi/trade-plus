package com.tradepulse.marketdata.job;

import java.time.Duration;
import java.time.Instant;
import java.util.EnumSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Async;
import org.springframework.stereotype.Component;

import com.tradepulse.marketdata.domain.IndicatorRecomputeJob;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.repo.IndicatorRecomputeJobRepository;
import com.tradepulse.marketdata.service.IndicatorRecomputeService;
import com.tradepulse.marketdata.service.IndicatorService;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

@Slf4j
@Component
@RequiredArgsConstructor
public class IndicatorRecomputeWorker {

    private final IndicatorRecomputeJobRepository jobRepository;
    private final IndicatorService indicatorService;
    private final Object claimLock = new Object();

    // Field default (not constructor) so direct unit-test construction still works; Spring
    // overrides it from configuration.
    @Value("${tradepulse.marketdata.recompute.stale-running-timeout:10m}")
    private Duration staleRunningTimeout = Duration.ofMinutes(10);

    @Async
    public void processAsync(String jobId) {
        try {
            process(jobId);
        } catch (Exception ex) {
            log.error("Unexpected failure processing recompute job {}", jobId, ex);
            markFailed(
                    jobId,
                    ex.getMessage() == null ? ex.getClass().getSimpleName() : ex.getMessage());
        }
    }

    void process(String jobId) {
        IndicatorRecomputeJob job = claimRunning(jobId);
        if (job == null) {
            return;
        }

        try {
            Map<String, Object> scope = job.getScopeJson();
            List<String> instrumentIds = stringList(scope.get("instrumentIds"));
            List<String> intervals = stringList(scope.get("intervals"));
            Set<IndicatorType> indicators = parseIndicators(scope.get("indicators"));

            int done = 0;
            for (String instrumentId : instrumentIds) {
                for (String interval : intervals) {
                    if (isCancelled(jobId)) {
                        return;
                    }
                    indicatorService.recompute(instrumentId, interval, indicators);
                    done++;
                    updateProgress(jobId, done);
                }
            }
            if (isCancelled(jobId)) {
                return;
            }
            markSucceeded(jobId);
        } catch (Exception ex) {
            log.warn("Recompute job {} failed: {}", jobId, ex.getMessage());
            markFailed(
                    jobId,
                    ex.getMessage() == null ? ex.getClass().getSimpleName() : ex.getMessage());
        }
    }

    private IndicatorRecomputeJob claimRunning(String jobId) {
        synchronized (claimLock) {
            IndicatorRecomputeJob job = jobRepository.findByJobId(jobId).orElse(null);
            if (job == null) {
                return null;
            }
            if (IndicatorRecomputeService.STATUS_CANCELLED.equals(job.getStatus())) {
                return null;
            }
            if (!IndicatorRecomputeService.STATUS_PENDING.equals(job.getStatus())) {
                return null;
            }
            jobRepository.reapStaleRunning(
                    Instant.now().minus(staleRunningTimeout),
                    "reaped: RUNNING job heartbeat exceeded "
                            + staleRunningTimeout
                            + " (worker crash or stalled unit)");
            if (jobRepository.existsByStatus(IndicatorRecomputeService.STATUS_RUNNING)) {
                return null;
            }
            job.setStatus(IndicatorRecomputeService.STATUS_RUNNING);
            job.setStartedAt(Instant.now());
            job.setHeartbeatAt(Instant.now());
            return jobRepository.save(job);
        }
    }

    private void updateProgress(String jobId, int done) {
        jobRepository
                .findByJobId(jobId)
                .ifPresent(
                        job -> {
                            job.setProgressDone(done);
                            job.setHeartbeatAt(Instant.now());
                            jobRepository.save(job);
                        });
    }

    private boolean isCancelled(String jobId) {
        return jobRepository
                .findByJobId(jobId)
                .map(job -> IndicatorRecomputeService.STATUS_CANCELLED.equals(job.getStatus()))
                .orElse(false);
    }

    private void markSucceeded(String jobId) {
        jobRepository
                .findByJobId(jobId)
                .ifPresent(
                        job -> {
                            if (IndicatorRecomputeService.STATUS_CANCELLED.equals(job.getStatus())) {
                                return;
                            }
                            job.setStatus(IndicatorRecomputeService.STATUS_SUCCEEDED);
                            job.setProgressDone(job.getProgressTotal());
                            job.setFinishedAt(Instant.now());
                            jobRepository.save(job);
                        });
    }

    private void markFailed(String jobId, String message) {
        jobRepository
                .findByJobId(jobId)
                .ifPresent(
                        job -> {
                            if (IndicatorRecomputeService.STATUS_CANCELLED.equals(job.getStatus())) {
                                return;
                            }
                            job.setStatus(IndicatorRecomputeService.STATUS_FAILED);
                            job.setErrorMessage(truncate(message, 2000));
                            job.setFinishedAt(Instant.now());
                            jobRepository.save(job);
                        });
    }

    private static List<String> stringList(Object value) {
        if (!(value instanceof List<?> list)) {
            return List.of();
        }
        return list.stream().map(Object::toString).toList();
    }

    private static Set<IndicatorType> parseIndicators(Object value) {
        Set<IndicatorType> types = EnumSet.noneOf(IndicatorType.class);
        for (String name : stringList(value)) {
            types.add(IndicatorType.valueOf(name));
        }
        if (types.isEmpty()) {
            return EnumSet.allOf(IndicatorType.class);
        }
        return types;
    }

    private static String truncate(String message, int max) {
        if (message == null) {
            return null;
        }
        return message.length() <= max ? message : message.substring(0, max);
    }
}
