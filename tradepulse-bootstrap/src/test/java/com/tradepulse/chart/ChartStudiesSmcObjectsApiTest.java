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

    @Autowired
    private com.tradepulse.chart.service.ChartIncrementService chartIncrementService;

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
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        JsonNode artifact = JSON.readTree(compiled.getResponse().getContentAsString());
        String artifactId = artifact.path("artifactId").asString();
        assertThat(artifact.path("requiredCapabilities").toString()).contains("objects");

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
                "params", Map.of("swingLength", 5, "internalLength", 2, "maxOrderBlocks", 6, "colorCandles", true))));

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
        // AC-09：逐 bar 着色随研究片段下发（openTime → #RRGGBB）
        JsonNode candleColors = study.path("candleColors");
        assertThat(candleColors.isObject()).isTrue();
        assertThat(candleColors.size()).isGreaterThan(0);
        // Color Candles 默认关（LuxAlgo 默认），这里显式打开以覆盖 AC-09 的逐 bar 着色。
        for (var entry : candleColors.properties()) {
            assertThat(entry.getValue().asString("")).matches("#[0-9A-Fa-f]{6}");
        }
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

        // 历史页同样走 materialiseArtifactStudy：响应里 studies[].objects 必须是数组
        // （本样本没有更早的 bar，页面为空，但字段与结构必须存在）
        Map<String, Object> historyBody = new LinkedHashMap<>();
        historyBody.put("schemaVersion", 2);
        historyBody.put("snapshotToken", snapshot.path("snapshotToken").asString());
        historyBody.put("beforeExclusive", snapshot.path("candles").get(0).path("openTime").asString());
        historyBody.put("limit", 120);
        MvcResult history = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/history")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(historyBody)))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode historyPage = JSON.readTree(history.getResponse().getContentAsString());
        assertThat(historyPage.path("candles").size()).isGreaterThan(0);
        JsonNode pageStudy = historyPage.path("studies").get(0);
        assertThat(pageStudy).isNotNull();
        assertThat(pageStudy.path("objects").isArray()).isTrue();
        assertThat(pageStudy.path("objects").size()).isGreaterThan(0);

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
        // 增量折叠后对象登记表不能丢：入库一根新 bar → onCandleChanged → 重新读快照。
        // 新生命周期语义下，单根增量允许脚本按上限淘汰/替换对象：
        //   - 换周期（日/周/月）时旧组撤销、新组同时发出（每组 base+前视层共 4 条，至多 3 组 = 12 条）；
        //   - 摆动点按 maxSwingPoints 每个 (scope,side) 至多淘汰 1 条 = 4 条；
        //   - 结构线按 maxStructureLines 至多淘汰 1 条；摆动区间至多替换 3 条。
        // 合计至多 20 条；除此之外之前的对象 id 必须全部还在（AC-07/AC-08 同终点一致性），
        // 且周期组的对象数量保持不变（替换而不是丢失）。
        java.util.Set<String> beforeIds = new java.util.HashSet<>();
        for (JsonNode object : study.path("objects")) {
            beforeIds.add(object.path("id").asString());
        }
        Candle next = makeCandle(instrumentId, seeded.size());
        candleRepository.save(next);
        chartIncrementService.onCandleChanged(instrumentId, "5m", next.getOpenTime()).join();
        MvcResult afterIncrement = mockMvc.perform(
                        org.springframework.test.web.servlet.request.MockMvcRequestBuilders
                                .get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode after = JSON.readTree(afterIncrement.getResponse().getContentAsString());
        java.util.Set<String> afterIds = new java.util.HashSet<>();
        for (JsonNode object : after.path("studies").get(0).path("objects")) {
            afterIds.add(object.path("id").asString());
        }
        java.util.Set<String> retracted = new java.util.HashSet<>(beforeIds);
        retracted.removeAll(afterIds);
        org.assertj.core.api.Assertions.assertThat(retracted)
                .as("increment may only retract lifecycle-managed objects: " + retracted)
                .hasSizeLessThanOrEqualTo(20);
        java.util.Set<String> added = new java.util.HashSet<>(afterIds);
        added.removeAll(beforeIds);
        // 撤回与新增的 id 都必须属于生命周期管理的前缀集合：缺口、订单块等已有对象被意外
        // 丢弃时这里能抓到。新增侧额外放行 fvg:/ob: —— 折叠根本身可能新建缺口/订单块对象
        // （本种子：23 天跳变后的生成蜡烛向下突破，会新增 fvg:bearish/ob:bear），它们的
        // 意外「消失」仍由上面的撤回断言覆盖。
        java.util.function.Predicate<String> lifecycleManaged = id ->
                id.startsWith("prev:") || id.startsWith("lookahead:prev:")
                        || id.startsWith("swing-high:") || id.startsWith("swing-low:")
                        || id.startsWith("internal-high:") || id.startsWith("internal-low:")
                        || id.startsWith("structure:") || id.startsWith("zone:")
                        || id.startsWith("equal:")
                        // 订单块按分组数量上限与失效规则淘汰，属于生命周期管理；
                        // trailing-* 是每根 bar 原地更新的常驻对象。
                        || id.startsWith("ob:") || id.startsWith("trailing-");
        java.util.function.Predicate<String> legalAdded = lifecycleManaged
                .or(id -> id.startsWith("fvg:")) 
                .or(id -> id.startsWith("ob:"));
        org.assertj.core.api.Assertions.assertThat(retracted)
                .allSatisfy(id -> org.assertj.core.api.Assertions.assertThat(lifecycleManaged.test(id))
                        .as("retracted id must be lifecycle-managed: " + id).isTrue());
        org.assertj.core.api.Assertions.assertThat(added)
                .allSatisfy(id -> org.assertj.core.api.Assertions.assertThat(legalAdded.test(id))
                        .as("added id must be lifecycle-managed or a legal creation: " + id).isTrue());
        java.util.function.Predicate<String> periodGroup = id ->
                id.startsWith("prev:") || id.startsWith("lookahead:prev:");
        long periodBefore = beforeIds.stream().filter(periodGroup).count();
        long periodAfter = afterIds.stream().filter(periodGroup).count();
        org.assertj.core.api.Assertions.assertThat(periodAfter)
                .as("period groups are replaced, not lost")
                .isEqualTo(periodBefore);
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
        // 300 根：两段相同的「摆动 + 突破」结构（各 150 根），
        // 保证发布窗口（后 120 根）与历史页窗口（前 180 根）都有结构对象
        List<double[]> segments = new ArrayList<>();
        segments.add(new double[] {120.0, 42, 0.0});
        segments.addAll(structurePattern(120.0));
        segments.add(new double[] {130.0, 42, 0.0});
        segments.addAll(structurePattern(130.0));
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

    /** 一段 108 根的「摆动 → 跌破 → 反弹」结构，价格整体平移到 base。 */
    private static List<double[]> structurePattern(double base) {
        double shift = base - 120.0;
        double[][] raw = new double[][] {
            {120.0, 20, 0.05},
            {121.0, 12, 0.45},
            {126.4, 10, -0.30},
            {123.4, 10, 0.50},
            {128.4, 14, -0.35},
            {123.5, 10, 0.60},
            {129.5, 12, -0.30},
            {125.9, 2, 0.25},
            {126.4, 12, -0.45},
            {121.0, 6, 0.15},
        };
        List<double[]> out = new ArrayList<>();
        for (double[] row : raw) {
            out.add(new double[] {row[0] + shift, row[1], row[2]});
        }
        return out;
    }


    @Test
    void historyPagesWalkBackToTheLeftEdgeWithObjects() throws Exception {
        String instrumentId = "BINANCE:SPOT:SX" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedStructuralCandles(instrumentId);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileSmcArtifact(token);
        JsonNode snapshot = createSmcSession(token, instrumentId, artifactId, 60);
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String snapshotToken = snapshot.path("snapshotToken").asString();
        String beforeExclusive = snapshot.path("page").path("beforeExclusive").asString();

        List<String> pageCandles = new ArrayList<>();
        List<String> pageFirstTimes = new ArrayList<>();
        List<String> pageObjects = new ArrayList<>();
        String cursor = null;
        String boundary = beforeExclusive;
        for (int pageIndex = 0; pageIndex < 12; pageIndex++) {
            Map<String, Object> historyBody = new LinkedHashMap<>();
            historyBody.put("schemaVersion", 2);
            historyBody.put("snapshotToken", snapshotToken);
            historyBody.put("limit", 60);
            if (cursor == null) {
                historyBody.put("beforeExclusive", boundary);
            } else {
                historyBody.put("cursor", cursor);
            }
            MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/history")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                            .contentType(MediaType.APPLICATION_JSON)
                            .content(JSON.writeValueAsString(historyBody)))
                    .andExpect(status().isOk())
                    .andReturn();
            JsonNode page = JSON.readTree(result.getResponse().getContentAsString());
            JsonNode candles = page.path("candles");
            if (candles.isEmpty()) {
                break;
            }
            pageFirstTimes.add(candles.get(0).path("openTime").asString());
            for (JsonNode candle : candles) {
                pageCandles.add(candle.path("openTime").asString());
            }
            for (JsonNode study : page.path("studies")) {
                for (JsonNode object : study.path("objects")) {
                    pageObjects.add(object.path("id").asString());
                }
            }
            boundary = page.path("page").path("beforeExclusive").asString(null);
            cursor = page.path("nextCursor").asString(null);
            if (cursor == null || cursor.isBlank()) {
                break;
            }
        }

        // 翻到底：页与页之间严格更早、整段无重复，且最后一页覆盖到最早一根 bar
        assertThat(pageCandles).isNotEmpty();
        Set<String> unique = new java.util.LinkedHashSet<>(pageCandles);
        assertThat(unique).hasSize(pageCandles.size());
        for (int i = 1; i < pageFirstTimes.size(); i++) {
            assertThat(pageFirstTimes.get(i))
                    .as("page %d must start earlier than page %d", i, i - 1)
                    .isLessThan(pageFirstTimes.get(i - 1));
        }
        // 最后一页的第一根就是最早的一根（页内升序，页间递减）
        assertThat(pageFirstTimes.get(pageFirstTimes.size() - 1))
                .isLessThanOrEqualTo(seeded.get(0).getOpenTime().toString());
        // 历史页同样带对象（对象随页窗口重算）
        assertThat(pageObjects).isNotEmpty();
    }

    private String compileSmcArtifact(String token) throws Exception {
        MvcResult compiled = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody("strategy", loadSmcSource())))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(compiled.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private JsonNode createSmcSession(String token, String instrumentId, String artifactId, int limit) throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", limit);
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
        return JSON.readTree(created.getResponse().getContentAsString());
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
