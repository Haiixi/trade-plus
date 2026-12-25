package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;

import tools.jackson.databind.JsonNode;

/**
 * 计算预算约束：钉住 historyStart 超预算 → 422 COMPUTATION_TOO_LARGE（有界加载，不全量读历史）；
 * 收盘 bar 推进超出预算 → chart.reset WINDOW_EXPIRED 重算（新 epoch），快照与全新未钉会话等价。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.chart-studies.max-computed-bars=160",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesBudgetApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ChartIncrementService chartIncrementService;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private UserRepository userRepository;

    private final List<Runnable> cleanups = new ArrayList<>();

    @AfterEach
    void cleanup() {
        for (int i = cleanups.size() - 1; i >= 0; i--) {
            try {
                cleanups.get(i).run();
            } catch (Exception ignored) {
                // 清理尽力而为
            }
        }
        cleanups.clear();
    }

    @Test
    void pinnedHistoryStartBeyondBudget_422ComputationTooLarge() throws Exception {
        String instrumentId = "BINANCE:SPOT:CB" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 200);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        // 窗口 [bar0..bar199] = 200 根 > 160 预算 → 422（有界查询按最新 161 根读取后判超）
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(sessionJson(instrumentId, 40, seeded.get(0).getOpenTime().toString(), null,
                                artifactStudy("trend", artifactId, "{\"factor\":6.0}"))))
                .andExpect(status().isUnprocessableEntity())
                .andReturn();
        JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
        assertThat(body.path("code").asString()).isEqualTo("COMPUTATION_TOO_LARGE");

        // windowStart 钉在恰好 160 根处 → 创建成功（预算边界内；发布窗口 = limit 40 根）
        JsonNode created = createSession(token, sessionJson(instrumentId, 40,
                seeded.get(40).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        cleanups.add(() -> deleteSessionQuietly(token, created.path("sessionId").asString()));
        assertThat(created.path("candles").size()).isEqualTo(40);
        assertThat(created.path("historyStart").asString())
                .isEqualTo(seeded.get(40).getOpenTime().toString());
    }

    @Test
    void insertBeyondBudget_resetsWindowExpired_snapshotEqualsFreshUnpinned() throws Exception {
        String instrumentId = "BINANCE:SPOT:CB" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 160);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        // 未钉会话：窗口 = limit + W = 40 + 120 = 160 = 预算边界 → 创建成功
        JsonNode created = createSession(token, sessionJson(instrumentId, 40,
                null, null, artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = created.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String oldEpoch = created.path("epoch").asString();

        var owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        var socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, oldEpoch, 1);

        Candle bar = makeCandle(instrumentId, 160);
        candleRepository.save(bar);
        chartIncrementService.onCandleChanged(instrumentId, "5m", bar.getOpenTime()).join();

        // 161 > 160 预算 → WINDOW_EXPIRED 重算（新 epoch、revision +1、缓冲清空）
        socket.awaitFrames(2, 30_000);
        JsonNode reset = socket.framesOfType("chart.reset").get(0);
        assertThat(reset.path("reason").asString()).isEqualTo("WINDOW_EXPIRED");
        assertThat(reset.path("action").asString()).isEqualTo("snapshot");
        assertThat(reset.path("epoch").asString()).isNotEqualTo(oldEpoch);
        assertThat(socket.framesOfType("chart.patch")).isEmpty();

        JsonNode rebased = getSessionSnapshot(token, sessionId);
        assertThat(rebased.path("revision").asInt()).isEqualTo(2);
        assertThat(rebased.path("epoch").asString()).isEqualTo(reset.path("epoch").asString());

        // 与全新未钉会话（limit 40，插入后创建）等价
        JsonNode fresh = createSession(token, sessionJson(instrumentId, 40,
                null, null, artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        cleanups.add(() -> deleteSessionQuietly(token, fresh.path("sessionId").asString()));
        assertThatSnapshotStateEquals(rebased, fresh);
    }

    // ------------------------------------------------------------------
    // helpers（与 ChartStudiesIncrementApiTest 同款）

    private void subscribe(MockSocket socket, String sessionId, String epoch, long afterRevision) {
        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":" + afterRevision + "}"));
        socket.awaitFrames(1, 5_000);
        JsonNode subscribed = socket.framesOfType("chart.subscribed").get(0);
        assertThat(subscribed.path("sessionId").asString()).isEqualTo(sessionId);
    }

    private static void assertThatSnapshotStateEquals(JsonNode live, JsonNode fresh) {
        for (String field : List.of("schemaVersion", "instrumentId", "interval", "mode", "streamable",
                "historyStart", "asOf", "dataAsOf", "calendar", "page", "candles", "studies")) {
            assertThat(live.path(field)).as("field %s", field).isEqualTo(fresh.path(field));
        }
    }

    private String compileReferenceArtifact(String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(REFERENCE_SOURCE)))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private static String compileBody(String sourceText) {
        java.util.Map<String, Object> body = new java.util.LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", sourceText);
        return JSON.writeValueAsString(body);
    }

    private JsonNode createSession(String token, String body) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private JsonNode getSessionSnapshot(String token, String sessionId) throws Exception {
        MvcResult result = mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                        .get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private void deleteSessionQuietly(String token, String sessionId) {
        if (sessionId == null || sessionId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                            .delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is(204));
        } catch (Exception ignored) {
            // 清理尽力而为
        }
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }
}
