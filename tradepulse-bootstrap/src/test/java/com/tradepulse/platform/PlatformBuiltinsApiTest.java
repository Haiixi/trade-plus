package com.tradepulse.platform;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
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

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * 需求 #3/#4/#8 集成验收：应用启动后（ApplicationRunner 幂等 seed）
 *
 * <ol>
 *   <li>{@code /api/v1/custom-indicators} 含平台 SMC 指标（完整源码、isPlatform=true、
 *       builtinKey=SMC、schemaVersion=2），且禁止删除/修改（403）；</li>
 *   <li>{@code /api/v1/strategies} 含平台超级趋势策略（完整源码、isPlatform=true、
 *       builtinKey=SUPERTREND_SPECIAL_PATTERNS），且禁止暂停/改版（403）；</li>
 *   <li>{@code /api/v1/chart-studies/artifacts} 含平台 SMC 与超级趋势产物，且登录用户可直接
 *       挂载创建图表会话（201）；平台产物禁止删除（403）；</li>
 *   <li>classpath 镜像副本与 runtime/python 原稿逐字节一致。</li>
 * </ol>
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class PlatformBuiltinsApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    private static final JsonMapper JSON = JsonMapper.builder().build();

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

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

    // ------------------------------------------------------------------
    // 1. 平台指标库（SMC）

    @Test
    void customIndicators_platformSmc_listedReadableAndReadOnly() throws Exception {
        String token = loginAccessToken();
        String smcSource = runtimeSource("smc_structure.py");

        JsonNode smc = findBuiltin(listCustomIndicators(token), "SMC");
        assertThat(smc).as("custom-indicators 列表必须包含平台 SMC 指标").isNotNull();
        assertThat(smc.path("isPlatform").asBoolean()).isTrue();
        assertThat(smc.path("builtinKey").asString()).isEqualTo("SMC");
        assertThat(smc.path("schemaVersion").asInt()).isEqualTo(2);
        assertThat(smc.path("status").asString()).isEqualTo("ACTIVE");
        assertThat(smc.path("overlay").asBoolean()).isTrue();
        assertThat(smc.path("warmup").asInt()).isEqualTo(60);
        assertThat(smc.path("name").asString()).isEqualTo("SMC 结构 · Smart Money Concepts");
        assertThat(smc.path("params").isArray() && smc.path("params").size() > 0).isTrue();
        assertThat(smc.path("series").get(0).path("key").asString()).isEqualTo("swingHigh");
        // 完整源码逐字节下发
        assertThat(smc.path("sourceText").asString()).isEqualTo(smcSource);

        // 其他新用户同样可读平台指标
        String freshToken = registerAndLogin();
        JsonNode freshSmc = findBuiltin(listCustomIndicators(freshToken), "SMC");
        assertThat(freshSmc).as("新用户也能读到平台 SMC 指标").isNotNull();

        // 平台指标只读：修改 → 403；删除 → 403
        String publicId = smc.path("publicId").asString();
        mockMvc.perform(
                        put("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"name\":\"hacked\"}"))
                .andExpect(status().isForbidden());
        mockMvc.perform(
                        delete("/api/v1/custom-indicators/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isForbidden());
    }

    // ------------------------------------------------------------------
    // 2. 平台策略库（超级趋势）

    @Test
    void strategies_platformSupertrend_listedReadableAndReadOnly() throws Exception {
        String token = loginAccessToken();
        String supertrendSource = runtimeSource("supertrend_special_patterns.py");

        // 用户策略排在平台策略之前
        MvcResult created = mockMvc.perform(
                        post("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"name\":\"my-own\",\"assetClass\":\"CN_STOCK\","
                                                + "\"dialect\":\"PYTHON\",\"sourceText\":"
                                                + jsonString("def on_bar(ctx):\n    return {'side': 'FLAT'}\n")
                                                + "}"))
                .andExpect(status().isCreated())
                .andReturn();
        String myPublicId = JSON.readTree(created.getResponse().getContentAsString())
                .path("publicId").asString();

        JsonNode items = listStrategies(token);
        JsonNode supertrend = findBuiltin(items, "SUPERTREND_SPECIAL_PATTERNS");
        assertThat(supertrend).as("strategies 列表必须包含平台超级趋势策略").isNotNull();
        assertThat(supertrend.path("isPlatform").asBoolean()).isTrue();
        assertThat(supertrend.path("status").asString()).isEqualTo("ACTIVE");
        assertThat(supertrend.path("assetClass").asString()).isEqualTo("CRYPTO");
        assertThat(supertrend.path("latestVersion").path("transpileStatus").asString()).isEqualTo("OK");
        // 列表概要不带源码（既有契约：源码只在详情下发）
        JsonNode detail0 = getStrategyDetail(token, supertrend.path("publicId").asString());
        assertThat(detail0.path("latestVersion").path("sourceText").asString())
                .as("平台策略完整源码随详情 latestVersion 下发")
                .isEqualTo(supertrendSource);

        int mineIdx = indexOfPublicId(items, myPublicId);
        int platformIdx = indexOfPublicId(items, supertrend.path("publicId").asString());
        assertThat(mineIdx).as("用户策略必须排在平台策略之前").isLessThan(platformIdx);

        // 详情：只读 + 参数元数据（5 个）+ 无订阅
        String publicId = supertrend.path("publicId").asString();
        JsonNode detail = getStrategyDetail(token, publicId);
        assertThat(detail.path("isPlatform").asBoolean()).isTrue();
        assertThat(detail.path("builtinKey").asString()).isEqualTo("SUPERTREND_SPECIAL_PATTERNS");
        assertThat(detail.path("subscriptions").isArray() && detail.path("subscriptions").isEmpty())
                .as("平台策略不创建 strategy_subscriptions").isTrue();
        assertThat(detail.path("params").size()).isEqualTo(5);
        assertThat(detail.path("params").get(0).path("key").asString()).isEqualTo("factor");
        // 分组元数据与 supertrend_special_patterns.py 的 META.params 一致（策略页概览与行情图同源）
        assertThat(detail.path("params").get(0).path("group").asString()).isEqualTo("trend");
        assertThat(detail.path("params").get(0).path("groupLabels").path("en").asString())
                .isEqualTo("SUPERTREND");
        assertThat(detail.path("params").get(0).path("tooltip").path("zh").asString())
                .isEqualTo("超级趋势通道的 ATR 倍数，数值越大反转越迟钝");
        assertThat(detail.path("params").get(1).path("group").asString()).isEqualTo("risk");
        assertThat(detail.path("params").get(4).path("groupLabels").path("zh").asString())
                .isEqualTo("止盈与风控");

        // 平台策略只读：pause/resume/addVersion/execution → 403
        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/pause")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isForbidden());
        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/resume")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isForbidden());
        mockMvc.perform(
                        post("/api/v1/strategies/" + publicId + "/versions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        "{\"sourceText\":"
                                                + jsonString("def on_bar(ctx):\n    return {'side': 'FLAT'}\n")
                                                + "}"))
                .andExpect(status().isForbidden());
        mockMvc.perform(
                        put("/api/v1/strategies/" + publicId + "/execution")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"mode\":\"OFF\"}"))
                .andExpect(status().isForbidden());
    }

    // ------------------------------------------------------------------
    // 3. 平台图表产物（挂载会话）

    @Test
    void chartArtifacts_platformListed_sessionMountable_andDeleteForbidden() throws Exception {
        String token = loginAccessToken();
        String smcArtifactId = null;
        String supertrendArtifactId = null;
        final String[] sessionId = {null};
        String instrumentId = "BINANCE:SPOT:PB" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 300);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        try {
            JsonNode items = listArtifacts(token);
            JsonNode smc = findBuiltin(items, "SMC");
            JsonNode supertrend = findBuiltin(items, "SUPERTREND_SPECIAL_PATTERNS");
            assertThat(smc).as("artifacts 列表必须包含平台 SMC 产物").isNotNull();
            assertThat(supertrend).as("artifacts 列表必须包含平台超级趋势产物").isNotNull();
            assertThat(smc.path("isPlatform").asBoolean()).isTrue();
            assertThat(supertrend.path("isPlatform").asBoolean()).isTrue();
            assertThat(smc.path("studyKind").asString()).isEqualTo("indicator");
            assertThat(supertrend.path("studyKind").asString()).isEqualTo("strategy");
            smcArtifactId = smc.path("artifactId").asString();
            supertrendArtifactId = supertrend.path("artifactId").asString();

            // 直接挂载平台产物创建图表会话（SMC + 超级趋势同会话，默认参数）
            Map<String, Object> body = new LinkedHashMap<>();
            body.put("schemaVersion", 2);
            body.put("instrumentId", instrumentId);
            body.put("interval", "5m");
            body.put("mode", "confirmed");
            body.put("limit", 120);
            body.put("rendererCapabilities",
                    List.of("line", "segments", "fillBetween", "marker", "objects", "barColor"));
            body.put("studies", List.of(
                    Map.of(
                            "instanceId", "smc",
                            "sourceRef", Map.of("kind", "artifact", "artifactId", smcArtifactId),
                            "paneId", "main"),
                    Map.of(
                            "instanceId", "supertrend",
                            "sourceRef",
                            Map.of("kind", "artifact", "artifactId", supertrendArtifactId),
                            "paneId", "main")));
            MvcResult sessionResult = mockMvc.perform(
                            post("/api/v1/chart-studies/sessions")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content(JSON.writeValueAsString(body)))
                    .andExpect(status().isCreated())
                    .andReturn();
            JsonNode snapshot =
                    JSON.readTree(sessionResult.getResponse().getContentAsString());
            sessionId[0] = snapshot.path("sessionId").asString();
            cleanups.add(() -> deleteSessionQuietly(token, sessionId[0]));
            assertThat(snapshot.path("studies").size()).isEqualTo(2);

            // 新用户同样能挂载平台产物（回退解析）
            String freshToken = registerAndLogin();
            List<Candle> freshSeeded = seedCryptoInstrumentAndCandles(instrumentId + "F", 300);
            cleanups.add(() -> cleanupInstrument(instrumentId + "F", freshSeeded));
            Map<String, Object> freshBody = new LinkedHashMap<>();
            freshBody.put("schemaVersion", 2);
            freshBody.put("instrumentId", instrumentId + "F");
            freshBody.put("interval", "5m");
            freshBody.put("mode", "confirmed");
            freshBody.put("limit", 120);
            freshBody.put("rendererCapabilities",
                    List.of("line", "segments", "fillBetween", "marker", "objects", "barColor"));
            freshBody.put("studies", List.of(Map.of(
                    "instanceId", "smc",
                    "sourceRef", Map.of("kind", "artifact", "artifactId", smcArtifactId),
                    "paneId", "main")));
            mockMvc.perform(
                            post("/api/v1/chart-studies/sessions")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + freshToken)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content(JSON.writeValueAsString(freshBody)))
                    .andExpect(status().isCreated());

            // 平台产物禁止删除
            mockMvc.perform(
                            delete("/api/v1/chart-studies/artifacts/" + smcArtifactId)
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isForbidden());
        } finally {
            if (sessionId[0] != null) {
                deleteSessionQuietly(token, sessionId[0]);
            }
        }
    }

    // ------------------------------------------------------------------
    // 4. 镜像副本一致性

    @Test
    void platformScriptClasspathCopies_matchRuntimeSources() throws Exception {
        for (String script : List.of("smc_structure.py", "supertrend_special_patterns.py")) {
            String runtime = runtimeSource(script);
            String classpathCopy;
            try (var in = getClass().getResourceAsStream("/platform-scripts/" + script)) {
                assertThat(in).as("classpath:platform-scripts/%s 必须存在", script).isNotNull();
                classpathCopy = new String(in.readAllBytes(), StandardCharsets.UTF_8);
            }
            assertThat(classpathCopy).as("platform-scripts/%s 与 runtime 原稿不一致", script).isEqualTo(runtime);
        }
    }

    // ------------------------------------------------------------------
    // helpers

    private JsonNode listCustomIndicators(String token) throws Exception {
        MvcResult result = mockMvc.perform(
                        get("/api/v1/custom-indicators")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private JsonNode listStrategies(String token) throws Exception {
        MvcResult result = mockMvc.perform(
                        get("/api/v1/strategies")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("items");
    }

    private JsonNode listArtifacts(String token) throws Exception {
        MvcResult result = mockMvc.perform(
                        get("/api/v1/chart-studies/artifacts")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("items");
    }

    private JsonNode getStrategyDetail(String token, String publicId) throws Exception {
        MvcResult result = mockMvc.perform(
                        get("/api/v1/strategies/" + publicId)
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private static JsonNode findBuiltin(JsonNode items, String builtinKey) {
        if (items.isArray()) {
            for (JsonNode item : items) {
                if (builtinKey.equals(item.path("builtinKey").asString(null))) {
                    return item;
                }
            }
        }
        return null;
    }

    private static int indexOfPublicId(JsonNode items, String publicId) {
        for (int i = 0; i < items.size(); i++) {
            if (publicId.equals(items.get(i).path("publicId").asString(null))) {
                return i;
            }
        }
        return Integer.MAX_VALUE;
    }

    private List<Candle> seedCryptoInstrumentAndCandles(String instrumentId, int count) {
        Instant now = Instant.parse("2026-11-20T00:00:00Z");
        instrumentRepository.save(new Instrument(
                instrumentId,
                AssetClass.CRYPTO,
                "BINANCE",
                instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                "Platform Builtins Test",
                "BTC",
                "USDT",
                "SPOT",
                "ACTIVE",
                now,
                now));
        // 交替上/下行段（各 40 根）→ SMC/超级趋势都能算出结构
        Instant openTime = Instant.parse("2026-11-24T00:00:00Z");
        List<Candle> candles = new ArrayList<>(count);
        double price = 100.0;
        double drift = 0.5;
        for (int i = 0; i < count; i++) {
            if (i > 0 && i % 40 == 0) {
                drift = -drift;
            }
            double open = price;
            double close = price + drift;
            double high = Math.max(open, close) + 0.4;
            double low = Math.min(open, close) - 0.4;
            price = close;
            candles.add(new Candle(
                    instrumentId,
                    "BINANCE",
                    "5m",
                    openTime.plusSeconds(i * 300L),
                    BigDecimal.valueOf(open),
                    BigDecimal.valueOf(high),
                    BigDecimal.valueOf(low),
                    BigDecimal.valueOf(close),
                    BigDecimal.valueOf(1000),
                    "TEST",
                    openTime.plusSeconds(i * 300L + 300),
                    now));
        }
        return candleRepository.saveAll(candles);
    }

    private void cleanupInstrument(String instrumentId, List<Candle> seeded) {
        candleRepository.deleteAllInBatch(seeded);
        instrumentRepository.findByInstrumentId(instrumentId).ifPresent(instrumentRepository::delete);
    }

    private void deleteSessionQuietly(String token, String sessionId) {
        try {
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andReturn();
        } catch (Exception ignored) {
            // 清理尽力而为
        }
    }

    /** 与 ChartStudiesApiTest 同源：模块内/仓库根两种 cwd 的仓库相对候选序。 */
    private static String runtimeSource(String script) throws Exception {
        for (Path candidate : new Path[] {
                Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts", script),
                Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts", script)}) {
            if (Files.exists(candidate)) {
                return Files.readString(candidate, StandardCharsets.UTF_8);
            }
        }
        throw new IllegalStateException("runtime script not found: " + script);
    }

    private String loginAccessToken() throws Exception {
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + SEED_EMAIL
                                        + "\",\"password\":\"" + SEED_PASSWORD + "\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private String registerAndLogin() throws Exception {
        String email = "pb-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isCreated());
        MvcResult result = mockMvc.perform(
                        post("/api/v1/auth/login")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private static String jsonString(String raw) {
        StringBuilder sb = new StringBuilder("\"");
        for (char c : raw.toCharArray()) {
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\n' -> sb.append("\\n");
                default -> {
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                }
            }
        }
        return sb.append('"').toString();
    }
}
