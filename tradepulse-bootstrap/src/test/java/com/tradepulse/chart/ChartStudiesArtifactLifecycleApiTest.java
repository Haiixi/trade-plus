package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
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
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders;

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.chart.service.ChartSessionRegistry;
import com.tradepulse.marketdata.domain.Candle;

import tools.jackson.databind.JsonNode;

/**
 * AC-05 私有产物的生命周期与撤权：删除产物要终止引用它的会话（订阅者收到
 * {@code chart.reset ARTIFACT_REVOKED}），未知/他人产物统一 404，删除后同一源码再编译
 * 生成新产物，已删除产物不能再被新会话引用。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesArtifactLifecycleApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private UserRepository userRepository;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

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
    void deleteArtifact_revokesReferencingSessions_andEmitsArtifactRevokedReset() throws Exception {
        String instrumentId = "BINANCE:SPOT:CA" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 40);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        JsonNode session = createSession(token, sessionJson(instrumentId, 20, null, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = session.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        var owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, session.path("epoch").asString(), 1);

        JsonNode deleted = deleteArtifact(token, artifactId);
        assertThat(deleted.path("artifactId").asString()).isEqualTo(artifactId);
        List<String> revoked = new ArrayList<>();
        deleted.path("revokedSessions").forEach(n -> revoked.add(n.asString()));
        assertThat(revoked).containsExactly(sessionId);

        // 订阅者收到 chart.reset：action=session、reason=ARTIFACT_REVOKED
        socket.awaitFrames(1, 30_000);
        JsonNode reset = socket.framesOfType("chart.reset").get(0);
        assertThat(reset.path("sessionId").asString()).isEqualTo(sessionId);
        assertThat(reset.path("reason").asString())
                .isEqualTo(ChartSessionRegistry.RESET_ARTIFACT_REVOKED);
        assertThat(reset.path("action").asString()).isEqualTo("session");

        // 会话已终止：快照 404
        assertThat(snapshotStatus(token, sessionId)).isEqualTo(404);
        // 产物已删除：列表里没有它
        JsonNode artifacts = listArtifacts(token);
        boolean present = false;
        for (JsonNode item : artifacts.path("items")) {
            if (artifactId.equals(item.path("artifactId").asString())) {
                present = true;
            }
        }
        assertThat(present).isFalse();
    }

    @Test
    void deleteArtifact_leavesSessionsOfOtherArtifactsAlone() throws Exception {
        String instrumentId = "BINANCE:SPOT:CA" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 40);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactA = compileReferenceArtifact(token, REFERENCE_SOURCE);
        // 源码摘要不同才会生成第二个产物（尾部 Python 注释即可，语义不变）
        String artifactB = compileReferenceArtifact(token, REFERENCE_SOURCE + "\n# variant\n");
        JsonNode sessionA = createSession(token, sessionJson(instrumentId, 20, null, null,
                artifactStudy("trend", artifactA, "{\"factor\":6.0}")));
        JsonNode sessionB = createSession(token, sessionJson(instrumentId, 20, null, null,
                artifactStudy("trend2", artifactB, "{\"factor\":4.0}")));
        String idA = sessionA.path("sessionId").asString();
        String idB = sessionB.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, idA));
        cleanups.add(() -> deleteSessionQuietly(token, idB));

        JsonNode deleted = deleteArtifact(token, artifactA);
        List<String> revoked = new ArrayList<>();
        deleted.path("revokedSessions").forEach(n -> revoked.add(n.asString()));
        assertThat(revoked).containsExactly(idA);

        assertThat(snapshotStatus(token, idA)).isEqualTo(404);
        assertThat(snapshotStatus(token, idB)).isEqualTo(200);
    }

    @Test
    void deleteArtifact_unknownForeignOrMalformed_returns404Or400() throws Exception {
        String token = loginAccessToken();
        // 非法 UUID → 400
        assertThat(deleteArtifactStatus(token, "not-a-uuid")).isEqualTo(400);
        // 未知 UUID → 404
        assertThat(deleteArtifactStatus(token, UUID.randomUUID().toString())).isEqualTo(404);
        // 他人产物 → 404（且不泄露存在性）
        String otherEmail = "artifact-other-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        String otherToken = registerAndLogin(otherEmail);
        String otherArtifact = compileReferenceArtifact(otherToken);
        assertThat(deleteArtifactStatus(token, otherArtifact)).isEqualTo(404);
    }

    @Test
    void recompilingSameSourceAfterDelete_createsFreshArtifact() throws Exception {
        String token = loginAccessToken();
        String first = compileReferenceArtifact(token);
        // 同一源码再编译 → 命中编译缓存（200，同一 artifactId）
        MvcResult cached = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(REFERENCE_SOURCE)))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(JSON.readTree(cached.getResponse().getContentAsString()).path("artifactId").asString())
                .isEqualTo(first);

        deleteArtifact(token, first);
        // 删除后同一源码重新编译 → 新产物（201，不同 artifactId）
        MvcResult recompiled = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(REFERENCE_SOURCE)))
                .andExpect(status().isCreated())
                .andReturn();
        String fresh = JSON.readTree(recompiled.getResponse().getContentAsString()).path("artifactId").asString();
        assertThat(fresh).isNotEqualTo(first);
    }

    @Test
    void deletedArtifact_cannotBeReferencedByNewSession() throws Exception {
        String instrumentId = "BINANCE:SPOT:CA" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 20);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        deleteArtifact(token, artifactId);

        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(sessionJson(instrumentId, 10, null, null,
                                artifactStudy("trend", artifactId, "{\"factor\":6.0}"))))
                .andExpect(status().isNotFound())
                .andReturn();
        assertThat(JSON.readTree(result.getResponse().getContentAsString()).path("code").asString())
                .isEqualTo("NOT_FOUND");
    }

    // ------------------------------------------------------------------
    // helpers

    private void subscribe(MockSocket socket, String sessionId, String epoch, long afterRevision) {
        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":" + afterRevision + "}"));
        socket.awaitFrames(1, 5_000);
        JsonNode subscribed = socket.framesOfType("chart.subscribed").get(0);
        assertThat(subscribed.path("sessionId").asString()).isEqualTo(sessionId);
    }

    private String compileReferenceArtifact(String token) throws Exception {
        return compileReferenceArtifact(token, REFERENCE_SOURCE);
    }

    private String compileReferenceArtifact(String token, String source) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(source)))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private static String compileBody(String sourceText) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", sourceText);
        return JSON.writeValueAsString(body);
    }

    private JsonNode deleteArtifact(String token, String artifactId) throws Exception {
        MvcResult result = mockMvc.perform(delete("/api/v1/chart-studies/artifacts/" + artifactId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private int deleteArtifactStatus(String token, String artifactId) throws Exception {
        return mockMvc.perform(delete("/api/v1/chart-studies/artifacts/" + artifactId)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andReturn()
                .getResponse()
                .getStatus();
    }

    private JsonNode listArtifacts(String token) throws Exception {
        MvcResult result = mockMvc.perform(MockMvcRequestBuilders.get("/api/v1/chart-studies/artifacts")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private int snapshotStatus(String token, String sessionId) throws Exception {
        return mockMvc.perform(MockMvcRequestBuilders
                        .get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andReturn()
                .getResponse()
                .getStatus();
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

    private void deleteSessionQuietly(String token, String sessionId) {
        if (sessionId == null || sessionId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(MockMvcRequestBuilders
                            .delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is(204));
        } catch (Exception ignored) {
            // 已被产物删除终止的会话，DELETE 返回 204（墓碑）或已不存在，清理尽力而为
        }
    }

    private String loginAccessToken() throws Exception {
        return login(SEED_EMAIL, SEED_PASSWORD);
    }

    private String login(String email, String password) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"" + password + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private String registerAndLogin(String email) throws Exception {
        mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\",\"displayName\":\"artifact\"}"))
                .andExpect(status().is2xxSuccessful());
        return login(email, "secret123");
    }
}
