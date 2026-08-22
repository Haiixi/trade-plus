package com.tradepulse.marketdata;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.IndicatorRecomputeJob;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.indicator.IndicatorParams;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.IndicatorRecomputeJobRepository;
import com.tradepulse.marketdata.repo.IndicatorSeriesRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.service.IndicatorRecomputeService;

@SpringBootTest
@AutoConfigureMockMvc
class RecomputeApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private IndicatorSeriesRepository indicatorSeriesRepository;

    @Autowired
    private IndicatorRecomputeJobRepository jobRepository;

    @Autowired
    private UserRepository userRepository;

    @BeforeEach
    void clearRunningJobs() {
        for (IndicatorRecomputeJob job : jobRepository.findAll()) {
            if (IndicatorRecomputeService.STATUS_RUNNING.equals(job.getStatus())
                    || IndicatorRecomputeService.STATUS_PENDING.equals(job.getStatus())) {
                job.setStatus(IndicatorRecomputeService.STATUS_FAILED);
                job.setErrorMessage("cleared by test");
                job.setFinishedAt(Instant.now());
                jobRepository.save(job);
            }
        }
    }

    @Test
    void recompute_smallScope_returns202_andSucceeds() throws Exception {
        String instrumentId = "CN:SPOT:RC" + UUID.randomUUID().toString().substring(0, 8);
        seedInstrumentWithCandles(instrumentId);

        String token = loginAccessToken();
        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/marketdata/indicators/recompute")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {
                                                  "instrumentIds": ["%s"],
                                                  "intervals": ["1d"],
                                                  "indicators": ["MA"]
                                                }
                                                """
                                                        .formatted(instrumentId)))
                        .andExpect(status().isAccepted())
                        .andExpect(jsonPath("$.jobId").isString())
                        .andReturn();

        String jobId = jsonField(created, "jobId");
        String status = awaitTerminalStatus(token, jobId);
        assertThat(status).isEqualTo(IndicatorRecomputeService.STATUS_SUCCEEDED);

        mockMvc.perform(
                        get("/api/v1/marketdata/indicators/recompute/" + jobId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("SUCCEEDED"))
                .andExpect(jsonPath("$.progressDone").value(1))
                .andExpect(jsonPath("$.progressTotal").value(1));

        mockMvc.perform(
                        get("/api/v1/marketdata/indicators/recompute")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items").isArray())
                .andExpect(jsonPath("$.items[0].jobId").value(jobId));

        long cached =
                indicatorSeriesRepository
                        .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
                                instrumentId, "1d", "MA", IndicatorParams.MA_5_10_20)
                        .size();
        assertThat(cached).isEqualTo(6);
    }

    @Test
    void recompute_twice_sameScope_isIdempotent() throws Exception {
        String instrumentId = "CN:SPOT:RC" + UUID.randomUUID().toString().substring(0, 8);
        seedInstrumentWithCandles(instrumentId);
        String token = loginAccessToken();

        for (int i = 0; i < 2; i++) {
            MvcResult created =
                    mockMvc.perform(
                                    post("/api/v1/marketdata/indicators/recompute")
                                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                            .contentType(MediaType.APPLICATION_JSON)
                                            .content(
                                                    """
                                                    {
                                                      "instrumentIds": ["%s"],
                                                      "intervals": ["1d", "1w"],
                                                      "indicators": ["MA"]
                                                    }
                                                    """
                                                            .formatted(instrumentId)))
                            .andExpect(status().isAccepted())
                            .andReturn();
            String jobId = jsonField(created, "jobId");
            String status = awaitTerminalStatus(token, jobId);
            assertThat(status)
                    .as("recompute attempt %s", i + 1)
                    .isEqualTo(IndicatorRecomputeService.STATUS_SUCCEEDED);
        }

        long cached =
                indicatorSeriesRepository
                        .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
                                instrumentId, "1d", "MA", IndicatorParams.MA_5_10_20)
                        .size();
        assertThat(cached).isEqualTo(6);
    }

    @Test
    void recompute_whenRunningExists_returns409() throws Exception {
        String token = loginAccessToken();
        Long userId =
                userRepository
                        .findByEmailIgnoreCase(SEED_EMAIL)
                        .orElseThrow()
                        .getId();
        IndicatorRecomputeJob blocker =
                new IndicatorRecomputeJob(
                        UUID.randomUUID().toString(),
                        userId,
                        Map.of("instrumentIds", List.of(), "intervals", List.of("1d")),
                        IndicatorRecomputeService.STATUS_RUNNING,
                        0,
                        1,
                        Instant.now());
        blocker.setStartedAt(Instant.now());
        jobRepository.save(blocker);

        mockMvc.perform(
                        post("/api/v1/marketdata/indicators/recompute")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {
                                          "instrumentIds": ["CN:SPOT:DOESNOTEXIST"],
                                          "intervals": ["1d"],
                                          "indicators": ["MA"]
                                        }
                                        """))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("RECOMPUTE_IN_PROGRESS"));
    }

    @Test
    void recompute_staleRunningJob_isReapedAndEnqueueSucceeds() throws Exception {
        String instrumentId = "CN:SPOT:RC" + UUID.randomUUID().toString().substring(0, 8);
        seedInstrumentWithCandles(instrumentId);
        String token = loginAccessToken();
        Long userId =
                userRepository
                        .findByEmailIgnoreCase(SEED_EMAIL)
                        .orElseThrow()
                        .getId();
        // Orphaned RUNNING job: worker crashed 11 minutes ago (timeout is 10m).
        IndicatorRecomputeJob orphan =
                new IndicatorRecomputeJob(
                        UUID.randomUUID().toString(),
                        userId,
                        Map.of("instrumentIds", List.of(), "intervals", List.of("1d")),
                        IndicatorRecomputeService.STATUS_RUNNING,
                        0,
                        1,
                        Instant.now().minusSeconds(660));
        orphan.setStartedAt(Instant.now().minusSeconds(660));
        orphan.setHeartbeatAt(Instant.now().minusSeconds(660));
        jobRepository.save(orphan);

        MvcResult created =
                mockMvc.perform(
                                post("/api/v1/marketdata/indicators/recompute")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {
                                                  "instrumentIds": ["%s"],
                                                  "intervals": ["1d"],
                                                  "indicators": ["MA"]
                                                }
                                                """
                                                        .formatted(instrumentId)))
                        .andExpect(status().isAccepted())
                        .andReturn();

        String jobId = jsonField(created, "jobId");
        assertThat(awaitTerminalStatus(token, jobId)).isEqualTo(IndicatorRecomputeService.STATUS_SUCCEEDED);
        assertThat(jobRepository.findByJobId(orphan.getJobId()))
                .hasValueSatisfying(
                        job -> {
                            assertThat(job.getStatus()).isEqualTo(IndicatorRecomputeService.STATUS_FAILED);
                            assertThat(job.getErrorMessage()).contains("reaped");
                        });
    }

    @Test
    void cancel_pending_returnsCancelled() throws Exception {
        String token = loginAccessToken();
        String jobId = insertOwnedJob(IndicatorRecomputeService.STATUS_PENDING);

        mockMvc.perform(
                        post("/api/v1/marketdata/indicators/recompute/" + jobId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.jobId").value(jobId))
                .andExpect(jsonPath("$.status").value("CANCELLED"))
                .andExpect(jsonPath("$.finishedAt").isNotEmpty());
    }

    @Test
    void cancel_foreignUser_returns403() throws Exception {
        String ownerToken = loginAccessToken();
        String jobId = insertOwnedJob(IndicatorRecomputeService.STATUS_PENDING);
        String otherToken = registerAccessToken();

        mockMvc.perform(
                        post("/api/v1/marketdata/indicators/recompute/" + jobId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isForbidden())
                .andExpect(jsonPath("$.code").value("FORBIDDEN"));

        mockMvc.perform(
                        get("/api/v1/marketdata/indicators/recompute/" + jobId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + ownerToken))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("PENDING"));
    }

    @Test
    void cancel_terminal_returns409() throws Exception {
        String token = loginAccessToken();
        String jobId = insertOwnedJob(IndicatorRecomputeService.STATUS_SUCCEEDED);

        mockMvc.perform(
                        post("/api/v1/marketdata/indicators/recompute/" + jobId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.code").value("CONFLICT"));
    }

    @Test
    void cancel_missing_returns404() throws Exception {
        String token = loginAccessToken();
        mockMvc.perform(
                        post("/api/v1/marketdata/indicators/recompute/does-not-exist/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
    }

    private String insertOwnedJob(String status) {
        Long userId =
                userRepository
                        .findByEmailIgnoreCase(SEED_EMAIL)
                        .orElseThrow()
                        .getId();
        String jobId = UUID.randomUUID().toString();
        IndicatorRecomputeJob job =
                new IndicatorRecomputeJob(
                        jobId,
                        userId,
                        Map.of("instrumentIds", List.of("CN:SPOT:X"), "intervals", List.of("1d")),
                        status,
                        0,
                        1,
                        Instant.now());
        if (IndicatorRecomputeService.STATUS_SUCCEEDED.equals(status)
                || IndicatorRecomputeService.STATUS_FAILED.equals(status)
                || "CANCELLED".equals(status)) {
            job.setFinishedAt(Instant.now());
        }
        jobRepository.save(job);
        return jobId;
    }

    private String registerAccessToken() throws Exception {
        String email = "rc-cancel-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + email
                                                        + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private void seedInstrumentWithCandles(String instrumentId) {
        Instant now = Instant.parse("2026-08-01T07:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CN_STOCK,
                        "CN",
                        "RC",
                        "Recompute Test",
                        null,
                        "CNY",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));

        Instant base = Instant.parse("2026-07-01T00:00:00Z");
        for (int i = 0; i < 10; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            candleRepository.save(
                    new Candle(
                            instrumentId,
                            "CN",
                            "1d",
                            base.plusSeconds(i * 86400L),
                            close,
                            close,
                            close,
                            close,
                            new BigDecimal("1000"),
                            "CSV_IMPORT",
                            now,
                            now));
        }
    }

    private String awaitTerminalStatus(String token, String jobId) throws Exception {
        String status = "PENDING";
        for (int i = 0; i < 50; i++) {
            MvcResult result =
                    mockMvc.perform(
                                    get("/api/v1/marketdata/indicators/recompute/" + jobId)
                                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                            .andExpect(status().isOk())
                            .andReturn();
            status = jsonField(result, "status");
            if ("SUCCEEDED".equals(status)
                    || "FAILED".equals(status)
                    || "CANCELLED".equals(status)) {
                return status;
            }
            Thread.sleep(100L);
        }
        throw new AssertionError("Job did not reach terminal status: " + jobId + " last=" + status);
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                "{\"email\":\""
                                                        + SEED_EMAIL
                                                        + "\",\"password\":\""
                                                        + SEED_PASSWORD
                                                        + "\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return jsonField(result, "accessToken");
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":\"";
        int start = json.indexOf(needle);
        if (start < 0) {
            throw new IllegalStateException("Field not found: " + field + " in " + json);
        }
        start += needle.length();
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }
}
