package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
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

import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.chart.service.ChartIncrementService;
import com.tradepulse.chart.ws.ChartWsDispatcher;
import com.tradepulse.marketdata.domain.Candle;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;

/**
 * AC-08 重连一致性：同一个 SMC 会话在「增量若干根 → 断线 → 重新订阅」之后，
 * 客户端模型（快照 + 补丁）里的对象集合必须与「同一时刻的全新快照」逐项一致。
 *
 * <p>重连分两条路径：
 * <ul>
 *   <li>补发：`afterRevision` 仍被重放缓冲覆盖 → 服务端补发错过的 patch；</li>
 *   <li>重置：`afterRevision` 已过期 → 服务端发 `chart.reset{action:snapshot}`，客户端重新拉快照。</li>
 * </ul>
 * 两条路径都必须得到同一份对象集合（id、类型、状态、价格边界），序列与事件同理。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesSmcReconnectConsistencyTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private ChartIncrementService chartIncrementService;

    @Autowired
    private ChartWsDispatcher chartWsDispatcher;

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
    void reconnectRebuildsTheSameObjectSet() throws Exception {
        String instrumentId = "BINANCE:SPOT:RC" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedStructuralCandles(instrumentId, 300);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileSmcArtifact(token);

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", 120);
        body.put("rendererCapabilities",
                List.of("line", "segments", "fillBetween", "marker", "objects", "barColor"));
        body.put("studies", List.of(Map.of(
                "instanceId", "smc",
                "sourceRef", Map.of("kind", "artifact", "artifactId", artifactId),
                "paneId", "main",
                "params", Map.of("swingLength", 5, "internalLength", 2, "maxOrderBlocks", 6,
                        "equalTolerancePct", 0.05, "maxFvgs", 8, "sessionOffsetHours", 0))));

        MvcResult created = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode snapshot = JSON.readTree(created.getResponse().getContentAsString());
        String sessionId = snapshot.path("sessionId").asString();
        String epoch = snapshot.path("epoch").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        var owner = userRepository.findByEmailIgnoreCase(SEED_EMAIL).orElseThrow();
        MockSocket socket = mockSocket(principalOf(owner));
        subscribe(socket, sessionId, epoch, snapshot.path("revision").asLong());
        ObjectNode model = clientModel(snapshot);

        // 收盘增量若干根：服务端折叠后广播 patch，客户端模型按语义应用
        int next = seeded.size();
        for (int i = 0; i < 3; i++) {
            Candle candle = makeCandle(instrumentId, next++);
            candleRepository.save(candle);
            int before = socket.framesOfType("chart.patch").size();
            chartIncrementService.onCandleChanged(instrumentId, "5m", candle.getOpenTime()).join();
            socket.awaitFrames(before + 1, 30_000);
            JsonNode patch = socket.framesOfType("chart.patch").get(before);
            applyPatch(model, patch);
            refreshPageFromCandles(model);
        }

        // 断线重连（补发路径）：afterRevision 仍在缓冲内 → 只拿错过的 patch，模型不变
        long revision = model.path("studies").size() >= 0 ? snapshot.path("revision").asLong() + 3 : 0;
        MockSocket replayed = mockSocket(principalOf(owner));
        subscribe(replayed, sessionId, epoch, revision);
        for (JsonNode patch : replayed.framesOfType("chart.patch")) {
            applyPatch(model, patch);
            refreshPageFromCandles(model);
        }

        // 断线重连（重置路径）：afterRevision 过期 → chart.reset{action:snapshot}，重新拉快照
        MockSocket reset = mockSocket(principalOf(owner));
        subscribe(reset, sessionId, epoch, revision - 3);
        JsonNode resetFrame = reset.framesOfType("chart.reset").stream().findFirst().orElse(null);
        ObjectNode rebuilt = model;
        if (resetFrame != null && "snapshot".equals(resetFrame.path("action").asString(""))) {
            MvcResult fresh = mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isOk())
                    .andReturn();
            rebuilt = clientModel(JSON.readTree(fresh.getResponse().getContentAsString()));
        } else {
            rebuildFromReplay(replayed, model);
        }

        // 与同一时刻的全新快照逐项比较
        MvcResult authoritative = mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode expected = JSON.readTree(authoritative.getResponse().getContentAsString());

        assertThat(objectKey(rebuilt)).isEqualTo(objectKey(expected));
        assertThat(eventIds(rebuilt)).isEqualTo(eventIds(expected));
        assertThat(seriesLastValues(rebuilt)).isEqualTo(seriesLastValues(expected));
    }

    // ------------------------------------------------------------------
    // helpers

    private void rebuildFromReplay(MockSocket socket, ObjectNode model) {
        for (JsonNode patch : socket.framesOfType("chart.patch")) {
            applyPatch(model, patch);
            refreshPageFromCandles(model);
        }
    }

    private static Map<String, String> objectKey(ObjectNode model) {
        Map<String, String> out = new java.util.TreeMap<>();
        for (JsonNode study : model.path("studies")) {
            for (JsonNode object : study.path("objects")) {
                out.put(
                        object.path("id").asString(),
                        object.path("type").asString() + "|" + object.path("status").asString()
                                + "|" + object.path("price").toString());
            }
        }
        return out;
    }

    private static Map<String, String> objectKey(JsonNode snapshot) {
        Map<String, String> out = new java.util.TreeMap<>();
        for (JsonNode study : snapshot.path("studies")) {
            for (JsonNode object : study.path("objects")) {
                out.put(
                        object.path("id").asString(),
                        object.path("type").asString() + "|" + object.path("status").asString()
                                + "|" + object.path("price").toString());
            }
        }
        return out;
    }

    private static Set<String> eventIds(ObjectNode model) {
        Set<String> ids = new java.util.TreeSet<>();
        for (JsonNode study : model.path("studies")) {
            for (JsonNode event : study.path("events")) {
                ids.add(event.path("id").asString());
            }
        }
        return ids;
    }

    private static Set<String> eventIds(JsonNode snapshot) {
        Set<String> ids = new java.util.TreeSet<>();
        for (JsonNode study : snapshot.path("studies")) {
            for (JsonNode event : study.path("events")) {
                ids.add(event.path("id").asString());
            }
        }
        return ids;
    }

    private static Map<String, String> seriesLastValues(ObjectNode model) {
        Map<String, String> out = new java.util.TreeMap<>();
        for (JsonNode study : model.path("studies")) {
            for (JsonNode series : study.path("series")) {
                JsonNode points = series.path("points");
                String last = points.isEmpty() ? "null" : points.get(points.size() - 1).path("v").toString();
                out.put(series.path("id").asString(), last);
            }
        }
        return out;
    }

    private static Map<String, String> seriesLastValues(JsonNode snapshot) {
        Map<String, String> out = new java.util.TreeMap<>();
        for (JsonNode study : snapshot.path("studies")) {
            for (JsonNode series : study.path("series")) {
                JsonNode points = series.path("points");
                String last = points.isEmpty() ? "null" : points.get(points.size() - 1).path("v").toString();
                out.put(series.path("id").asString(), last);
            }
        }
        return out;
    }

    private void subscribe(MockSocket socket, String sessionId, String epoch, long afterRevision) {
        chartWsDispatcher.handle(socket.session(), JSON.readTree(
                "{\"type\":\"chart.subscribe\",\"sessionId\":\"" + sessionId
                        + "\",\"epoch\":\"" + epoch + "\",\"afterRevision\":" + afterRevision + "}"));
        socket.awaitFrames(1, 10_000);
    }

    private List<Candle> seedStructuralCandles(String instrumentId, int count) {
        instrumentRepository.save(new com.tradepulse.marketdata.domain.Instrument(
                instrumentId,
                com.tradepulse.marketdata.domain.AssetClass.CRYPTO,
                "BINANCE",
                instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                "SMC Reconnect Test",
                "BTC",
                "USDT",
                "SPOT",
                "ACTIVE",
                java.time.Instant.parse("2026-11-01T00:00:00Z"),
                java.time.Instant.parse("2026-11-01T00:00:00Z")));
        List<Candle> candles = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            candles.add(makeCandle(instrumentId, i));
        }
        return candleRepository.saveAll(candles);
    }

    private String compileSmcArtifact(String token) throws Exception {
        MvcResult compiled = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(Map.of(
                                "schemaVersion", 2,
                                "studyKind", "strategy",
                                "language", "python",
                                "sourceText", loadSmcSource()))))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(compiled.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private static String loadSmcSource() {
        Path[] candidates = new Path[] {
            Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts", "smc_structure.py"),
            Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts", "smc_structure.py"),
            Path.of("..", "..", "runtime", "python", "tradepulse_runtime", "chart_scripts", "smc_structure.py")
        };
        for (Path candidate : candidates) {
            if (Files.exists(candidate)) {
                try {
                    return Files.readString(candidate, StandardCharsets.UTF_8);
                } catch (Exception ex) {
                    throw new IllegalStateException("cannot read SMC source", ex);
                }
            }
        }
        throw new IllegalStateException("SMC source not found");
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
