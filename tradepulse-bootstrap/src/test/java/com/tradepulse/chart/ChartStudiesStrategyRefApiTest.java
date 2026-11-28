package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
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
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.tradepulse.marketdata.domain.Candle;

import tools.jackson.databind.JsonNode;

/**
 * AC-05：只读策略源引用。图表会话可以引用**某个策略的固定版本**，把它 `on_bar(ctx)` 的
 * side 序列与方向变化事件画出来；源码只读（图表侧拿不到写入口），版本固定（同策略新版本
 * 不影响已建会话）。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesStrategyRefApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final String STRATEGY_SOURCE = """
            def on_bar(ctx):
                i = ctx["index"]
                if i < 3:
                    return {"side": "FLAT"}
                if i < 6:
                    return {"side": "LONG"}
                return {"side": "SHORT"}
            """;

    @Autowired
    private MockMvc mockMvc;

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
    void strategySourceRefRendersReadOnlySignals() throws Exception {
        String token = loginAccessToken();
        JsonNode strategy = createStrategy(token);
        String publicId = strategy.path("publicId").asString();
        int versionNo = strategy.path("latestVersion").path("versionNo").asInt();
        assertThat(publicId).isNotBlank();
        assertThat(versionNo).isGreaterThan(0);

        String instrumentId = "BINANCE:SPOT:ST" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", 40);
        body.put("rendererCapabilities", List.of("line", "segments", "marker"));
        body.put("studies", List.of(Map.of(
                "instanceId", "sig",
                "sourceRef", Map.of("kind", "strategy", "publicId", publicId, "versionNo", versionNo),
                "paneId", "main")));

        MvcResult created = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode snapshot = JSON.readTree(created.getResponse().getContentAsString());
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        JsonNode study = snapshot.path("studies").get(0);
        assertThat(study.path("instanceId").asString()).isEqualTo("sig");
        assertThat(study.path("sourceRef").path("kind").asString()).isEqualTo("strategy");
        assertThat(study.path("sourceRef").path("versionNo").asInt()).isEqualTo(versionNo);
        assertThat(study.path("series").get(0).path("id").asString()).isEqualTo("side");
        assertThat(study.path("series").get(0).path("points").size()).isGreaterThan(0);

        // 逐 bar 的 side 值：0,0,0,1,1,1,-1,…（窗口内至少出现多空两种方向）
        List<Integer> sides = new ArrayList<>();
        for (JsonNode point : study.path("series").get(0).path("points")) {
            sides.add(point.path("v").asInt());
        }
        assertThat(sides).contains(1);
        assertThat(sides).contains(-1);

        // 方向变化事件：开多 / 平多 / 开空 各至少一次，且都有 marker
        List<String> kinds = new ArrayList<>();
        for (JsonNode event : study.path("events")) {
            kinds.add(event.path("kind").asString());
            assertThat(event.path("marker").path("position").asString()).isNotBlank();
        }
        assertThat(kinds).contains("openLong");
        assertThat(kinds).contains("closeLong");
        assertThat(kinds).contains("openShort");
        // 事件按 (order, anchorTime) 单调
        int previousOrder = -1;
        for (JsonNode event : study.path("events")) {
            assertThat(event.path("order").asInt()).isGreaterThanOrEqualTo(previousOrder);
            previousOrder = event.path("order").asInt();
        }
    }

    @Test
    void strategySourceRefRequiresVersionAndKnownStrategy() throws Exception {
        String token = loginAccessToken();
        JsonNode strategy = createStrategy(token);
        String publicId = strategy.path("publicId").asString();
        String instrumentId = "BINANCE:SPOT:SU" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 20);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));

        Map<String, Object> withoutVersion = sessionBody(instrumentId,
                Map.of("kind", "strategy", "publicId", publicId));
        mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(withoutVersion)))
                .andExpect(status().isBadRequest());

        Map<String, Object> unknownStrategy = sessionBody(instrumentId,
                Map.of("kind", "strategy", "publicId", UUID.randomUUID().toString(), "versionNo", 1));
        mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(unknownStrategy)))
                .andExpect(status().isNotFound());

        Map<String, Object> unknownVersion = sessionBody(instrumentId,
                Map.of("kind", "strategy", "publicId", publicId, "versionNo", 999));
        mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(unknownVersion)))
                .andExpect(status().isNotFound());
    }

    // ------------------------------------------------------------------
    // helpers

    private static Map<String, Object> sessionBody(String instrumentId, Map<String, Object> sourceRef) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", 20);
        body.put("rendererCapabilities", List.of("line", "segments", "marker"));
        body.put("studies", List.of(Map.of("instanceId", "sig", "sourceRef", sourceRef, "paneId", "main")));
        return body;
    }

    private JsonNode createStrategy(String token) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/strategies")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(Map.of(
                                "name", "chart-ref-" + UUID.randomUUID().toString().substring(0, 8),
                                "assetClass", "CRYPTO",
                                "dialect", "PYTHON",
                                "sourceText", STRATEGY_SOURCE))))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
        assertThat(body.path("status").asString()).isEqualTo("ACTIVE");
        return body;
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private void deleteSessionQuietly(String token, String sessionId) {
        try {
            mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                            .delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is(204));
        } catch (Exception ignored) {
            // 已释放/已回收
        }
    }
}
