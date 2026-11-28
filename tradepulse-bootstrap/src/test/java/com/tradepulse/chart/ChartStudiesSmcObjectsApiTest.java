package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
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

import com.tradepulse.marketdata.domain.Candle;

import tools.jackson.databind.JsonNode;

/**
 * AC-08 的对象层端到端：SMC 结构研究经真实 Python worker 计算后，快照里的
 * {@code studies[].objects} 必须带稳定 id、类型与价格边界（不再被宿主丢成空数组）。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesSmcObjectsApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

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
    void smcStudySnapshotCarriesValidatedObjects() throws Exception {
        String instrumentId = "BINANCE:SPOT:SM" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedStructuralCandles(instrumentId);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String source = loadSmcSource();

        MvcResult compiled = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody("strategy", source)))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode artifact = JSON.readTree(compiled.getResponse().getContentAsString());
        String artifactId = artifact.path("artifactId").asString();
        assertThat(artifact.path("requiredCapabilities").toString()).contains("objects");

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", 240);
        body.put("rendererCapabilities",
                List.of("line", "segments", "fillBetween", "marker", "objects"));
        body.put("studies", List.of(Map.of(
                "instanceId", "smc",
                "sourceRef", Map.of("kind", "artifact", "artifactId", artifactId),
                "paneId", "main",
                "params", Map.of("swingLength", 5, "internalLength", 2, "maxOrderBlocks", 6))));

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
        JsonNode objects = study.path("objects");
        assertThat(objects.isArray()).isTrue();
        assertThat(objects.size()).isGreaterThan(0);

        Set<String> ids = new HashSet<>();
        for (JsonNode object : objects) {
            String id = object.path("id").asString("");
            assertThat(id).isNotBlank();
            assertThat(ids.add(id)).as("object ids must be unique: " + id).isTrue();
            assertThat(object.path("type").asString("")).isNotBlank();
            JsonNode price = object.path("price");
            boolean band = price.has("top") && price.has("bottom");
            boolean level = price.has("value");
            assertThat(band || level).as("object " + id + " needs price geometry").isTrue();
            if (band) {
                assertThat(price.path("top").asDouble())
                        .isGreaterThanOrEqualTo(price.path("bottom").asDouble());
            }
            if (object.hasNonNull("anchorTime")) {
                assertThat(object.path("anchorTime").asString()).endsWith("Z");
            }
        }

        boolean hasStructure = false;
        boolean hasOrderBlock = false;
        for (JsonNode object : objects) {
            String type = object.path("type").asString("");
            if (type.equals("bos") || type.equals("choch") || type.equals("swingHigh")
                    || type.equals("swingLow")) {
                hasStructure = true;
            }
            if (type.equals("orderBlock")) {
                hasOrderBlock = true;
            }
        }
        assertThat(hasStructure).as("SMC layer must publish structure objects").isTrue();
        assertThat(hasOrderBlock).as("a structural break must publish an order block").isTrue();

        // 快照重复读取字节一致：对象集合必须来自物化状态，而不是每次重算随机生成
        MvcResult again = mockMvc.perform(
                        org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                                .get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode second = JSON.readTree(again.getResponse().getContentAsString());
        assertThat(second.path("studies").get(0).path("objects").toString())
                .isEqualTo(objects.toString());
    }

    /**
     * 造一段有明确结构的 5m 行情：先在高位震荡形成摆动高点，随后跌破摆动低点（向下 BOS，
     * 产生看跌订单块），最后小幅反弹但不收盘越过订单块上沿 → 订单块在末根仍然存活。
     */
    private List<Candle> seedStructuralCandles(String instrumentId) {
        instrumentRepository.save(new com.tradepulse.marketdata.domain.Instrument(
                instrumentId,
                com.tradepulse.marketdata.domain.AssetClass.CRYPTO,
                "BINANCE",
                instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                "SMC Objects Test",
                "BTC",
                "USDT",
                "SPOT",
                "ACTIVE",
                java.time.Instant.parse("2026-11-01T00:00:00Z"),
                java.time.Instant.parse("2026-11-01T00:00:00Z")));
        double[][] segments = new double[][] {
            {120.0, 132, -0.02},
            {117.4, 20, 0.05},
            {118.4, 12, 0.45},
            {123.8, 10, -0.30},
            {120.8, 10, 0.50},
            {125.8, 14, -0.35},
            {120.9, 10, 0.60},
            {126.9, 12, -0.30},
            {123.3, 2, 0.25},
            {123.8, 12, -0.45},
            {118.4, 6, 0.15},
        };
        java.time.Instant openTime = java.time.Instant.parse("2026-11-01T00:00:00Z");
        java.time.Instant now = java.time.Instant.parse("2026-11-20T00:00:00Z");
        List<Candle> candles = new ArrayList<>();
        int index = 0;
        for (double[] segment : segments) {
            double price = segment[0];
            int length = (int) segment[1];
            double drift = segment[2];
            for (int i = 0; i < length; i++) {
                double open = price;
                double close = price + drift;
                double high = Math.max(open, close) + 0.15;
                double low = Math.min(open, close) - 0.15;
                java.time.Instant barOpen = openTime.plusSeconds(index * 300L);
                candles.add(new Candle(
                        instrumentId,
                        "BINANCE",
                        "5m",
                        barOpen,
                        java.math.BigDecimal.valueOf(open),
                        java.math.BigDecimal.valueOf(high),
                        java.math.BigDecimal.valueOf(low),
                        java.math.BigDecimal.valueOf(close),
                        java.math.BigDecimal.valueOf(10.0),
                        "TEST",
                        barOpen.plusSeconds(300),
                        now));
                price = close;
                index++;
            }
        }
        return candleRepository.saveAll(candles);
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

    private static String compileBody(String studyKind, String source) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", studyKind);
        body.put("language", "python");
        body.put("sourceText", source);
        return JSON.writeValueAsString(body);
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
        if (sessionId == null || sessionId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                            .delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is(204));
        } catch (Exception ignored) {
            // 已释放/已回收都算清理完成
        }
    }
}
