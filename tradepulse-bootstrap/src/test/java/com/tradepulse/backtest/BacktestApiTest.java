package com.tradepulse.backtest;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Instant;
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

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@AutoConfigureMockMvc
class BacktestApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String INSTRUMENT_ID = "CN:SPOT:000001.SZ";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @BeforeEach
    void ensureInstrument() {
        if (instrumentRepository.findByInstrumentId(INSTRUMENT_ID).isEmpty()) {
            Instant now = Instant.now();
            instrumentRepository.save(
                    new Instrument(
                            INSTRUMENT_ID,
                            AssetClass.CN_STOCK,
                            "CN",
                            "000001.SZ",
                            "Ping An Bank",
                            null,
                            "CNY",
                            "SPOT",
                            "ACTIVE",
                            now,
                            now));
        }
    }

    @Test
    void unauthenticated_returns401() throws Exception {
        mockMvc.perform(get("/api/v1/backtests")).andExpect(status().isUnauthorized());
    }

    @Test
    void create_activeStrategy_returnsPending() throws Exception {
        String token = loginAccessToken();
        String strategyId = createActiveStrategy(token, "bt-ok-" + UUID.randomUUID().toString().substring(0, 8));

        mockMvc.perform(
                        post("/api/v1/backtests")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"strategyPublicId":"%s",
                                         "instrumentId":"%s",
                                         "interval":"1d",
                                         "startTime":"2025-01-01T00:00:00Z",
                                         "endTime":"2025-01-10T00:00:00Z",
                                         "initialCash":"10000",
                                         "allowGaps":false}
                                        """
                                                .formatted(strategyId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.instrumentId").value(INSTRUMENT_ID))
                .andExpect(jsonPath("$.interval").value("1d"))
                .andExpect(jsonPath("$.strategyPublicId").value(strategyId))
                .andExpect(jsonPath("$.followLive").value(false))
                .andExpect(jsonPath("$.paramsHash").isNotEmpty());
    }

    @Test
    void create_followLive_returnsPendingWithFlag() throws Exception {
        String token = loginAccessToken();
        String strategyId =
                createActiveStrategy(token, "bt-live-" + UUID.randomUUID().toString().substring(0, 8));

        mockMvc.perform(
                        post("/api/v1/backtests")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"strategyPublicId":"%s",
                                         "instrumentId":"%s",
                                         "interval":"1d",
                                         "startTime":"2025-01-01T00:00:00Z",
                                         "endTime":"2025-01-10T00:00:00Z",
                                         "followLive":true}
                                        """
                                                .formatted(strategyId, INSTRUMENT_ID)))
                .andExpect(status().isCreated())
                .andExpect(jsonPath("$.status").value("PENDING"))
                .andExpect(jsonPath("$.followLive").value(true));
    }

    @Test
    void create_withoutInstrumentOrSubscription_returns400() throws Exception {
        String token = loginAccessToken();
        String strategyId = createActiveStrategy(token, "bt-nobind");

        mockMvc.perform(
                        post("/api/v1/backtests")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"strategyPublicId":"%s",
                                         "startTime":"2025-01-01T00:00:00Z",
                                         "endTime":"2025-01-10T00:00:00Z"}
                                        """
                                                .formatted(strategyId)))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.code").value("VALIDATION_ERROR"));
    }

    @Test
    void create_errorStrategy_returns409() throws Exception {
        String token = loginAccessToken();
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"bt-err","assetClass":"CN_STOCK","dialect":"PINE_LIKE","sourceText":"//@version=5"}
                                                """))
                        .andExpect(status().isCreated())
                        .andReturn();
        String strategyId = jsonField(create, "publicId");

        mockMvc.perform(
                        post("/api/v1/backtests")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"strategyPublicId":"%s",
                                         "startTime":"2025-01-01T00:00:00Z",
                                         "endTime":"2025-01-10T00:00:00Z"}
                                        """
                                                .formatted(strategyId)))
                .andExpect(status().isConflict());
    }

    @Test
    void cancel_pending_succeeds() throws Exception {
        String token = loginAccessToken();
        String strategyId = createActiveStrategy(token, "bt-cancel");
        MvcResult job =
                mockMvc.perform(
                                post("/api/v1/backtests")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"strategyPublicId":"%s",
                                                 "instrumentId":"%s",
                                                 "interval":"1d",
                                                 "startTime":"2025-01-01T00:00:00Z",
                                                 "endTime":"2025-01-10T00:00:00Z"}
                                                """
                                                        .formatted(strategyId, INSTRUMENT_ID)))
                        .andExpect(status().isCreated())
                        .andReturn();
        String jobId = jsonField(job, "publicId");

        mockMvc.perform(
                        post("/api/v1/backtests/" + jobId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CANCELLED"));

        mockMvc.perform(
                        post("/api/v1/backtests/" + jobId + "/cancel")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isConflict());
    }

    @Test
    void result_beforeWorker_returns404() throws Exception {
        String token = loginAccessToken();
        String strategyId = createActiveStrategy(token, "bt-result");
        MvcResult job =
                mockMvc.perform(
                                post("/api/v1/backtests")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"strategyPublicId":"%s",
                                                 "instrumentId":"%s",
                                                 "interval":"1d",
                                                 "startTime":"2025-01-01T00:00:00Z",
                                                 "endTime":"2025-01-10T00:00:00Z"}
                                                """
                                                        .formatted(strategyId, INSTRUMENT_ID)))
                        .andExpect(status().isCreated())
                        .andReturn();
        String jobId = jsonField(job, "publicId");

        mockMvc.perform(
                        get("/api/v1/backtests/" + jobId + "/result")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isNotFound());
    }

    private String createActiveStrategy(String token, String name) throws Exception {
        MvcResult create =
                mockMvc.perform(
                                post("/api/v1/strategies")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"name":"%s","assetClass":"CN_STOCK","dialect":"PYTHON",
                                                 "sourceText":"def on_bar(ctx):\\n    return {'side': 'FLAT'}\\n"}
                                                """
                                                        .formatted(name)))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        return jsonField(create, "publicId");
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
