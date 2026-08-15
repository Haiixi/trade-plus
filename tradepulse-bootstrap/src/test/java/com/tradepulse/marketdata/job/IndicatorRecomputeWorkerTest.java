package com.tradepulse.marketdata.job;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicReference;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import com.tradepulse.marketdata.domain.IndicatorRecomputeJob;
import com.tradepulse.marketdata.repo.IndicatorRecomputeJobRepository;
import com.tradepulse.marketdata.service.IndicatorRecomputeService;
import com.tradepulse.marketdata.service.IndicatorService;

@ExtendWith(MockitoExtension.class)
class IndicatorRecomputeWorkerTest {

    @Mock
    private IndicatorRecomputeJobRepository jobRepository;

    @Mock
    private IndicatorService indicatorService;

    private IndicatorRecomputeWorker worker;

    @BeforeEach
    void setUp() {
        worker = new IndicatorRecomputeWorker(jobRepository, indicatorService);
    }

    @Test
    void process_stopsMidLoop_whenStatusCancelled() {
        String jobId = "job-cancel-mid";
        AtomicReference<String> status =
                new AtomicReference<>(IndicatorRecomputeService.STATUS_PENDING);
        IndicatorRecomputeJob job =
                new IndicatorRecomputeJob(
                        jobId,
                        1L,
                        Map.of(
                                "instrumentIds",
                                List.of("CN:SPOT:A", "CN:SPOT:B"),
                                "intervals",
                                List.of("1d"),
                                "indicators",
                                List.of("MA")),
                        IndicatorRecomputeService.STATUS_PENDING,
                        0,
                        2,
                        Instant.now());

        when(jobRepository.findByJobId(jobId))
                .thenAnswer(
                        invocation -> {
                            job.setStatus(status.get());
                            return Optional.of(job);
                        });
        when(jobRepository.existsByStatus(IndicatorRecomputeService.STATUS_RUNNING))
                .thenReturn(false);
        when(jobRepository.save(any(IndicatorRecomputeJob.class)))
                .thenAnswer(
                        invocation -> {
                            IndicatorRecomputeJob saved = invocation.getArgument(0);
                            status.set(saved.getStatus());
                            return saved;
                        });
        org.mockito.Mockito.doAnswer(
                        invocation -> {
                            status.set(IndicatorRecomputeService.STATUS_CANCELLED);
                            return null;
                        })
                .when(indicatorService)
                .recompute(anyString(), anyString(), any());

        worker.process(jobId);

        verify(indicatorService, times(1))
                .recompute(anyString(), anyString(), any());
        assertThat(status.get()).isEqualTo(IndicatorRecomputeService.STATUS_CANCELLED);
        assertThat(job.getStatus()).isEqualTo(IndicatorRecomputeService.STATUS_CANCELLED);
        verify(jobRepository, never())
                .save(
                        org.mockito.ArgumentMatchers.argThat(
                                saved ->
                                        saved != null
                                                && IndicatorRecomputeService.STATUS_SUCCEEDED
                                                        .equals(saved.getStatus())));
    }

    @Test
    void claimRunning_returnsWithoutRecompute_whenAlreadyCancelled() {
        String jobId = "job-already-cancelled";
        IndicatorRecomputeJob job =
                new IndicatorRecomputeJob(
                        jobId,
                        1L,
                        Map.of(
                                "instrumentIds",
                                List.of("CN:SPOT:A"),
                                "intervals",
                                List.of("1d"),
                                "indicators",
                                List.of("MA")),
                        IndicatorRecomputeService.STATUS_CANCELLED,
                        0,
                        1,
                        Instant.now());
        when(jobRepository.findByJobId(jobId)).thenReturn(Optional.of(job));

        worker.process(jobId);

        verify(indicatorService, never()).recompute(anyString(), anyString(), any());
        verify(jobRepository, never()).save(any());
    }
}
