package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.UUID;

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

/**
 * 图表研究 HTTP 契约测试（schemaVersion=2 第 1 轮实现范围）。
 * base-url 指向死端口：强制 IndicatorRuntimeClient 走子进程通道（v1 适配器路径确定）。
 */
@SpringBootTest(properties = "tradepulse.python-runtime.base-url=http://127.0.0.1:59999")
@AutoConfigureMockMvc
class ChartStudiesApiTest {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    private static final tools.jackson.databind.json.JsonMapper JSON =
            tools.jackson.databind.json.JsonMapper.builder().build();

    /** 与 CustomIndicatorApiTest 相同仓根候选序读取参考策略原文（不拷贝进 Java 资源）。 */
    private static final String REFERENCE_SOURCE = loadReferenceSource();

    private static final String SMA_SOURCE_TMPL =
            "META = {\n"
                    + "    \"overlay\": False,\n"
                    + "    \"warmup\": %d,\n"
                    + "    \"params\": [{\"key\": \"n\", \"type\": \"int\", \"default\": 5, \"min\": 2, \"max\": 50}],\n"
                    + "    \"series\": [{\"key\": \"sma\", \"type\": \"line\", \"color\": \"#f0b90b\"}],\n"
                    + "}\n"
                    + "\n"
                    + "def compute(ctx):\n"
                    + "    bars = ctx[\"bars\"]\n"
                    + "    n = int(ctx[\"params\"][\"n\"])\n"
                    + "    out = []\n"
                    + "    for i in range(len(bars)):\n"
                    + "        if i + 1 < n:\n"
                    + "            continue\n"
                    + "        window = [float(b[\"close\"]) for b in bars[i + 1 - n : i + 1]]\n"
                    + "        out.append({\"openTime\": bars[i][\"openTime\"], \"values\": {\"sma\": sum(window) / n}})\n"
                    + "    return out\n";

    private static final String INVALID_SOURCE = "META = {'series': [{'key': 'a'}]}";

    @Autowired
    private MockMvc mockMvc;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private com.tradepulse.chart.repo.ChartArtifactRepository chartArtifactRepository;

    @Autowired
    private com.tradepulse.auth.repo.UserRepository userRepository;

    // ------------------------------------------------------------------
    // 编译

    @Test
    void compile_referenceArtifact_created201_thenRecompileHitsCache200() throws Exception {
        String token = loginAccessToken();
        // 编译缓存落在 chart_artifacts 表，跨测试运行持久 —— 只清空属主产物保证首编译走 201
        // 新建路径（平台内置产物是启动 seed 的只读行，不能整表清空）
        userRepository.findByEmailIgnoreCase(SEED_EMAIL).ifPresent(user ->
                chartArtifactRepository.deleteAll(
                        chartArtifactRepository.findByUserIdOrderByCreatedAtDesc(user.getId())));
        MvcResult first = compileArtifact(token);
        assertThat(first.getResponse().getStatus()).isEqualTo(201);
        String artifactId = JSON.readTree(first.getResponse().getContentAsString())
                .path("artifactId")
                .asString();
        assertThat(artifactId).isNotBlank();

        MvcResult second = compileArtifact(token);
        assertThat(second.getResponse().getStatus()).isEqualTo(200);
        assertThat(JSON.readTree(second.getResponse().getContentAsString()).path("artifactId").asString())
                .isEqualTo(artifactId);

        mockMvc.perform(get("/api/v1/chart-studies/artifacts")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(org.hamcrest.Matchers.greaterThanOrEqualTo(1)))
                .andExpect(jsonPath("$.items[0].studyKind").value("strategy"))
                .andExpect(jsonPath("$.items[0].sourceDigest").value(
                        org.hamcrest.Matchers.hasLength(64)))
                // 参数声明随列表下发（行情页改参输入的依据）
                .andExpect(jsonPath("$.items[0].params[0].key").value("factor"));
    }

    @Test
    void compile_pineLanguageAndBrokenPython_422WithDiagnostics() throws Exception {
        String token = loginAccessToken();
        String pine = "//@version=5\nindicator(\"Demo\", overlay=true)\nplot(hl2)\n";

        // pine 已支持（AC-06）：转译器在 Runtime 里，本测试的 Runtime 不可达 → 502 可重试
        MvcResult pineResult = postCompile(token, compileBody("indicator", "pine", pine)).andReturn();
        assertThat(pineResult.getResponse().getStatus()).isEqualTo(502);
        tools.jackson.databind.JsonNode pineBody = JSON.readTree(pineResult.getResponse().getContentAsString());
        assertThat(pineBody.path("artifactId").isNull() || pineBody.path("artifactId").isMissingNode()).isTrue();
        assertThat(pineBody.path("code").asString()).isEqualTo("UPSTREAM_ERROR");
        assertThat(pineBody.path("retryable").asBoolean()).isTrue();

        // 不支持的方言仍然 422 COMPILER_UNAVAILABLE
        MvcResult unsupported =
                postCompile(token, compileBody("indicator", "javascript", "plot(1)")).andReturn();
        assertThat(unsupported.getResponse().getStatus()).isEqualTo(422);
        tools.jackson.databind.JsonNode unsupportedBody =
                JSON.readTree(unsupported.getResponse().getContentAsString());
        assertThat(unsupportedBody.path("diagnostics").get(0).path("code").asString())
                .isEqualTo("COMPILER_UNAVAILABLE");
        assertThat(unsupportedBody.path("diagnostics").get(0).path("line").isNull()).isTrue();

        MvcResult broken = postCompile(token, compileBody("indicator", "python", INVALID_SOURCE)).andReturn();
        assertThat(broken.getResponse().getStatus()).isEqualTo(422);
        tools.jackson.databind.JsonNode brokenBody = JSON.readTree(broken.getResponse().getContentAsString());
        assertThat(brokenBody.path("artifactId").isNull()).isTrue();
        assertThat(brokenBody.path("diagnostics").get(0).path("code").asString()).isEqualTo("VALIDATION_FAILED");
        assertThat(brokenBody.path("diagnostics").get(0).path("message").asString()).isNotBlank();

        // schema 版本不符 → 400
        postCompile(token, compileBody("indicator", "python", INVALID_SOURCE)
                .replace("\"schemaVersion\":2", "\"schemaVersion\":1"))
                .andExpect(status().isBadRequest());

        // 空源码 → 400
        postCompile(token, compileBody("indicator", "python", "   "))
                .andExpect(status().isBadRequest());
    }

    @Test
    void artifacts_areScopedPerOwner() throws Exception {
        String token = loginAccessToken();
        compileArtifact(token);

        // 其他用户看不到属主产物；列表只剩平台内置产物（SMC + 超级趋势，全部 isPlatform）
        String otherToken = registerAndLogin();
        MvcResult list = mockMvc.perform(get("/api/v1/chart-studies/artifacts")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items.length()").value(2))
                .andReturn();
        tools.jackson.databind.JsonNode items =
                JSON.readTree(list.getResponse().getContentAsString()).path("items");
        for (tools.jackson.databind.JsonNode item : items) {
            assertThat(item.path("isPlatform").asBoolean())
                    .as("他人列表只能包含平台产物，不得泄露属主产物").isTrue();
        }
        // 属主列表：用户私有产物在前，平台产物在后
        mockMvc.perform(get("/api/v1/chart-studies/artifacts")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.items[0].isPlatform").value(false))
                .andExpect(jsonPath("$.items[0].studyKind").value("strategy"))
                .andExpect(jsonPath("$.items[1].isPlatform").value(true));
    }

    // ------------------------------------------------------------------
    // 会话

    @Test
    void createSession_artifactPlusV1Indicator_fullSnapshotShape() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 2300);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        String smaPublicId = createIndicator(token, 10);
        String sessionId = null;
        try {
            String body = sessionJson(instrumentId, 2000, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                    indicatorStudy("ma", smaPublicId, "{\"n\":5}"));
            MvcResult created = postSessionMvc(token, body, null);
            assertThat(created.getResponse().getStatus()).isEqualTo(201);
            tools.jackson.databind.JsonNode snap =
                    JSON.readTree(created.getResponse().getContentAsString());
            sessionId = snap.path("sessionId").asString();

            // 顶层字段
            assertThat(snap.path("schemaVersion").asInt()).isEqualTo(2);
            assertThat(snap.path("revision").asInt()).isEqualTo(1);
            assertThat(snap.path("streamable").asBoolean()).isTrue();
            assertThat(snap.path("mode").asString()).isEqualTo("confirmed");
            assertThat(snap.path("interval").asString()).isEqualTo("5m");
            assertThat(snap.path("epoch").asString()).hasSize(16);
            assertThat(snap.path("snapshotToken").asString()).isEqualTo(
                    snap.path("sessionId").asString() + ":" + snap.path("epoch").asString() + ":1");
            assertThat(snap.path("calendar").path("id").asString()).isEqualTo("crypto-24x7");
            assertThat(snap.path("calendar").path("timeZone").asString()).isEqualTo("UTC");
            // 行情 2300 根、limit 2000：发布窗口之前还有 300 根可翻 → hasMore=true
            assertThat(snap.path("page").path("hasMore").asBoolean()).isTrue();

            // candles：恰好 2000 根升序，closeTime = openTime + 5m
            tools.jackson.databind.JsonNode candles = snap.path("candles");
            assertThat(candles.size()).isEqualTo(2000);
            Instant prevOpen = null;
            for (tools.jackson.databind.JsonNode candle : candles) {
                Instant open = Instant.parse(candle.path("openTime").asString());
                assertThat(candle.path("closeTime").asString())
                        .isEqualTo(java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")
                                .withZone(java.time.ZoneOffset.UTC).format(open.plusSeconds(300)));
                assertThat(candle.path("state").asString()).isEqualTo("confirmed");
                if (prevOpen != null) {
                    assertThat(open.isAfter(prevOpen)).isTrue();
                }
                prevOpen = open;
            }
            // historyStart 比首根发布 K 线早 120 根（参考策略 warmup=120，为最大预热）
            Instant historyStart = Instant.parse(snap.path("historyStart").asString());
            assertThat(historyStart).isEqualTo(
                    Instant.parse(candles.get(0).path("openTime").asString()).minusSeconds(120 * 300L));
            assertThat(snap.path("page").path("beforeExclusive").asString())
                    .isEqualTo(candles.get(0).path("openTime").asString());
            // dataAsOf = 计入 bar 的最大 candle.asOf（种子按 closeTime 设置）
            assertThat(snap.path("dataAsOf").asString())
                    .isEqualTo(candles.get(1999).path("closeTime").asString());

            // artifact study（超级趋势参考）
            tools.jackson.databind.JsonNode trend = snap.path("studies").get(0);
            assertThat(trend.path("instanceId").asString()).isEqualTo("trend");
            assertThat(trend.path("paneId").asString()).isEqualTo("main");
            assertThat(trend.path("status").asString()).isEqualTo("ready");
            assertThat(trend.path("params").path("factor").asDouble()).isEqualTo(6.0);
            assertThat(trend.path("sourceRef").path("kind").asString()).isEqualTo("artifact");
            assertThat(trend.path("sourceRef").path("artifactId").asString()).isEqualTo(artifactId);
            assertThat(trend.path("sourceDigest").asString()).hasSize(64);
            tools.jackson.databind.JsonNode trendSeries = trend.path("series");
            assertThat(trendSeries.size()).isEqualTo(3);
            assertThat(trendSeries.get(0).path("id").asString()).isEqualTo("bull");
            assertThat(trendSeries.get(2).path("id").asString()).isEqualTo("hl2");
            assertThat(trendSeries.get(2).path("visible").asBoolean()).isFalse();
            for (tools.jackson.databind.JsonNode series : trendSeries) {
                assertThat(series.path("points").size()).isEqualTo(2000);
                assertThat(series.path("gapPolicy").asString()).isEqualTo("segments");
                assertThat(series.path("style").path("width").asInt()).isBetween(1, 5);
            }
            tools.jackson.databind.JsonNode fills = trend.path("fills");
            assertThat(fills.size()).isEqualTo(2);
            assertThat(fills.get(0).path("a").asString()).isEqualTo("bull");
            assertThat(fills.get(0).path("b").asString()).isEqualTo("hl2");
            assertThat(fills.get(1).path("a").asString()).isEqualTo("bear");
            assertThat(fills.get(1).path("b").asString()).isEqualTo("hl2");
            assertThat(trend.path("objects").size()).isEqualTo(0);

            // 事件：id 唯一、同 bar order 从 0 起、observedAt = confirmedAt = anchor + 5 分钟
            tools.jackson.databind.JsonNode events = trend.path("events");
            assertThat(events.size()).isGreaterThan(0);
            java.util.Set<String> ids = new java.util.HashSet<>();
            Map<String, List<Integer>> ordersByAnchor = new LinkedHashMap<>();
            for (tools.jackson.databind.JsonNode event : events) {
                assertThat(ids.add(event.path("id").asString())).isTrue();
                assertThat(event.path("observedAt").asString()).isEqualTo(event.path("confirmedAt").asString());
                Instant anchor = Instant.parse(event.path("anchorTime").asString());
                assertThat(Instant.parse(event.path("observedAt").asString()))
                        .isEqualTo(anchor.plusSeconds(300));
                ordersByAnchor
                        .computeIfAbsent(event.path("anchorTime").asString(), k -> new ArrayList<>())
                        .add(event.path("order").asInt());
            }
            for (List<Integer> orders : ordersByAnchor.values()) {
                assertThat(orders.get(0)).isEqualTo(0);
                for (int i = 1; i < orders.size(); i++) {
                    assertThat(orders.get(i)).isEqualTo(orders.get(i - 1) + 1);
                }
            }

            // v1 SMA 适配 study：点数与 K 线一致（稀疏 na → null，此处全覆盖）
            tools.jackson.databind.JsonNode ma = snap.path("studies").get(1);
            assertThat(ma.path("instanceId").asString()).isEqualTo("ma");
            assertThat(ma.path("status").asString()).isEqualTo("ready");
            assertThat(ma.path("params").path("n").asInt()).isEqualTo(5);
            assertThat(ma.path("sourceRef").path("kind").asString()).isEqualTo("indicator");
            assertThat(ma.path("series").size()).isEqualTo(1);
            assertThat(ma.path("series").get(0).path("id").asString()).isEqualTo("sma");
            assertThat(ma.path("series").get(0).path("points").size()).isEqualTo(2000);
            assertThat(ma.path("fills").size()).isEqualTo(0);
            assertThat(ma.path("events").size()).isEqualTo(0);

            // 重复 GET：字节一致且 revision 不变
            MvcResult first = getSessionSnapshot(token, sessionId);
            MvcResult second = getSessionSnapshot(token, sessionId);
            assertThat(first.getResponse().getContentAsString())
                    .isEqualTo(second.getResponse().getContentAsString());
            assertThat(JSON.readTree(first.getResponse().getContentAsString()).path("revision").asInt())
                    .isEqualTo(1);
        } finally {
            deleteSessionQuietly(token, sessionId);
            deleteIndicatorQuietly(token, smaPublicId);
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_limitOutOfRange_400() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            postSession(token, sessionJson(instrumentId, 2001, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}")), null)
                    .andExpect(status().isBadRequest());
            postSession(token, sessionJson(instrumentId, 0, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}")), null)
                    .andExpect(status().isBadRequest());
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_foreignArtifactAndIndicator_404() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        String smaPublicId = createIndicator(token, 10);
        try {
            String otherToken = registerAndLogin();
            postSession(otherToken, sessionJson(instrumentId, 50, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}")), null)
                    .andExpect(status().isNotFound());
            postSession(otherToken, sessionJson(instrumentId, 50, defaultCaps(), null, null,
                    indicatorStudy("ma", smaPublicId, "{}")), null)
                    .andExpect(status().isNotFound());
        } finally {
            deleteIndicatorQuietly(token, smaPublicId);
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_inactiveIndicator_422WithInstanceId() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        try {
            // v1 create：非法源码落库为 ERROR 状态
            MvcResult created =
                    mockMvc.perform(post("/api/v1/custom-indicators")
                                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                    .contentType(MediaType.APPLICATION_JSON)
                                    .content("{\"name\":\"坏指标\",\"sourceText\":"
                                            + jsonString(INVALID_SOURCE) + "}"))
                            .andExpect(status().isCreated())
                            .andExpect(jsonPath("$.status").value("ERROR"))
                            .andReturn();
            String publicId = JSON.readTree(created.getResponse().getContentAsString())
                    .path("publicId").asString();
            try {
                MvcResult result = postSessionMvc(token, sessionJson(instrumentId, 50, defaultCaps(), null, null,
                        indicatorStudy("ma", publicId, "{}")), null);
                assertThat(result.getResponse().getStatus()).isEqualTo(422);
                tools.jackson.databind.JsonNode body =
                        JSON.readTree(result.getResponse().getContentAsString());
                assertThat(body.path("code").asString()).isEqualTo("ARTIFACT_UNAVAILABLE");
                assertThat(body.path("instanceId").asString()).isEqualTo("ma");
            } finally {
                deleteIndicatorQuietly(token, publicId);
            }
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_strategyRefRequiresFixedVersion() throws Exception {
        // AC-05：strategy 引用已可用，但必须带固定 versionNo —— 只给 publicId 是 400
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        try {
            MvcResult result = postSessionMvc(token, sessionJson(instrumentId, 50, defaultCaps(), null, null,
                    strategyStudy("strat", UUID.randomUUID().toString())), null);
            assertThat(result.getResponse().getStatus()).isEqualTo(400);
            tools.jackson.databind.JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
            assertThat(body.path("code").asString()).isEqualTo("VALIDATION_ERROR");
            assertThat(body.path("message").asString()).contains("versionNo");
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_missingRendererCapability_422WithMissingList() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            MvcResult result = postSessionMvc(token, sessionJson(instrumentId, 50,
                    List.of("line", "segments", "histogram"), null, null,
                    artifactStudy("trend", artifactId, "{}")), null);
            assertThat(result.getResponse().getStatus()).isEqualTo(422);
            tools.jackson.databind.JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
            assertThat(body.path("code").asString()).isEqualTo("UNSUPPORTED_CAPABILITY");
            assertThat(body.path("instanceId").asString()).isEqualTo("trend");
            List<String> missing = new ArrayList<>();
            body.path("missingCapabilities").forEach(n -> missing.add(n.asString()));
            assertThat(missing).contains("fillBetween", "marker");
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_paneIdNonMain_422NamingInstance() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            Map<String, Object> study = artifactStudy("trend", artifactId, "{}");
            study.put("paneId", "sub");
            MvcResult result = postSessionMvc(token, sessionJson(instrumentId, 50, defaultCaps(), null, null, study), null);
            assertThat(result.getResponse().getStatus()).isEqualTo(422);
            tools.jackson.databind.JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
            assertThat(body.path("code").asString()).isEqualTo("UNSUPPORTED_CAPABILITY");
            assertThat(body.path("instanceId").asString()).isEqualTo("trend");
            assertThat(body.path("message").asString()).contains("trend");
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_idempotency_replaySameSession_conflictOnDifferentBody() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 100);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            String body = sessionJson(instrumentId, 50, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}"));
            MvcResult first = postSessionMvc(token, body, "key-A");
            assertThat(first.getResponse().getStatus()).isEqualTo(201);
            String sessionId = JSON.readTree(first.getResponse().getContentAsString())
                    .path("sessionId").asString();

            // 同键同体 → 200 同一会话
            MvcResult replay = postSessionMvc(token, body, "key-A");
            assertThat(replay.getResponse().getStatus()).isEqualTo(200);
            assertThat(JSON.readTree(replay.getResponse().getContentAsString()).path("sessionId").asString())
                    .isEqualTo(sessionId);

            // 同键异体 → 409
            String different = sessionJson(instrumentId, 40, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}"));
            postSession(token, different, "key-A").andExpect(status().isConflict());

            deleteSessionQuietly(token, sessionId);
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void deleteSession_204_thenIdempotent204_thenSnapshot404() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            MvcResult created = postSessionMvc(token, sessionJson(instrumentId, 30, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}")), null);
            assertThat(created.getResponse().getStatus()).isEqualTo(201);
            String sessionId = JSON.readTree(created.getResponse().getContentAsString())
                    .path("sessionId").asString();

            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
            // 墓碑幂等：重复删除仍 204
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
            mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNotFound());
            // 他人删除 → 统一 404
            String otherToken = registerAndLogin();
            MvcResult created2 = postSessionMvc(token, sessionJson(instrumentId, 30, defaultCaps(), null, null,
                    artifactStudy("trend", artifactId, "{}")), null);
            String sessionId2 = JSON.readTree(created2.getResponse().getContentAsString())
                    .path("sessionId").asString();
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId2)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken))
                    .andExpect(status().isNotFound());
            deleteSessionQuietly(token, sessionId2);
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_historyStartPinned_warmupTrimmingAndWarmingUp() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 150);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        String slowPublicId = createIndicator(token, 400);
        try {
            String historyStart = seeded.get(0).getOpenTime().toString();
            MvcResult created = postSessionMvc(token, sessionJson(instrumentId, 300, defaultCaps(),
                    historyStart, null,
                    artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                    indicatorStudy("ma", slowPublicId, "{\"n\":5}")), null);
            assertThat(created.getResponse().getStatus()).isEqualTo(201);
            tools.jackson.databind.JsonNode snap =
                    JSON.readTree(created.getResponse().getContentAsString());

            // historyStart 钉住首根 bar：全部 150 根发布
            assertThat(snap.path("candles").size()).isEqualTo(150);
            assertThat(snap.path("historyStart").asString())
                    .isEqualTo(snap.path("candles").get(0).path("openTime").asString());

            // artifact study（warmup 120）：前 120 根无输出，首点从第 121 根开始
            tools.jackson.databind.JsonNode trend = snap.path("studies").get(0);
            assertThat(trend.path("status").asString()).isEqualTo("ready");
            tools.jackson.databind.JsonNode bullPoints = trend.path("series").get(0).path("points");
            assertThat(bullPoints.size()).isEqualTo(30);
            assertThat(bullPoints.get(0).path("t").asString())
                    .isEqualTo(snap.path("candles").get(120).path("openTime").asString());

            // v1 study（warmup 400 > 150）：warmingUp + 空输出
            tools.jackson.databind.JsonNode ma = snap.path("studies").get(1);
            assertThat(ma.path("status").asString()).isEqualTo("warmingUp");
            assertThat(ma.path("series").get(0).path("points").size()).isEqualTo(0);
        } finally {
            deleteIndicatorQuietly(token, slowPublicId);
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_asOfReplay_returnsExactPrefixOfLiveSession() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 400);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        String smaPublicId = createIndicator(token, 10);
        try {
            String historyStart = seeded.get(0).getOpenTime().toString();
            String liveBody = sessionJson(instrumentId, 2000, defaultCaps(), historyStart, null,
                    artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                    indicatorStudy("ma", smaPublicId, "{\"n\":5}"));
            MvcResult live = postSessionMvc(token, liveBody, null);
            assertThat(live.getResponse().getStatus()).isEqualTo(201);
            tools.jackson.databind.JsonNode snapA = JSON.readTree(live.getResponse().getContentAsString());
            String sessionA = snapA.path("sessionId").asString();

            // bar 250 的 closeTime = openTime + 5m
            Instant bar250Open = Instant.parse(snapA.path("candles").get(250).path("openTime").asString());
            String asOf250 = java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")
                    .withZone(java.time.ZoneOffset.UTC).format(bar250Open.plusSeconds(300));
            MvcResult replay = postSessionMvc(token, sessionJson(instrumentId, 2000, defaultCaps(),
                    historyStart, asOf250,
                    artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                    indicatorStudy("ma", smaPublicId, "{\"n\":5}")), null);
            assertThat(replay.getResponse().getStatus()).isEqualTo(201);
            tools.jackson.databind.JsonNode snapB = JSON.readTree(replay.getResponse().getContentAsString());

            // 历史会话不可订阅，asOf 为请求值
            assertThat(snapB.path("streamable").asBoolean()).isFalse();
            assertThat(snapB.path("asOf").asString()).isEqualTo(asOf250);
            // 实时会话 asOf = 最新计入 bar 的 closeTime（bar 399）
            Instant bar399Open = Instant.parse(snapA.path("candles").get(399).path("openTime").asString());
            assertThat(snapA.path("asOf").asString())
                    .isEqualTo(java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")
                            .withZone(java.time.ZoneOffset.UTC).format(bar399Open.plusSeconds(300)));

            // candles = A 的前缀（bar 0..250）
            assertThat(snapB.path("candles"))
                    .isEqualTo(prefix(snapA.path("candles"), 251));
            // study 输出与事件 = A 限制到 openTime ≤ bar250
            for (int s = 0; s < 2; s++) {
                tools.jackson.databind.JsonNode seriesB = snapB.path("studies").get(s).path("series");
                tools.jackson.databind.JsonNode seriesA = snapA.path("studies").get(s).path("series");
                assertThat(seriesB.size()).isEqualTo(seriesA.size());
                for (int i = 0; i < seriesA.size(); i++) {
                    tools.jackson.databind.JsonNode expected = filterByTime(
                            seriesA.get(i).path("points"), bar250Open, true);
                    assertThat(seriesB.get(i).path("points")).isEqualTo(expected);
                    // 预热裁剪：trend warmup=120 → 131 点；SMA warmup=10 → 241 点
                }
                assertThat(snapB.path("studies").get(0).path("series").get(0).path("points").size())
                        .isEqualTo(131);
                assertThat(snapB.path("studies").get(1).path("series").get(0).path("points").size())
                        .isEqualTo(241);
                tools.jackson.databind.JsonNode eventsB = snapB.path("studies").get(s).path("events");
                tools.jackson.databind.JsonNode eventsA = snapA.path("studies").get(s).path("events");
                assertThat(eventsB).isEqualTo(filterByTime(eventsA, bar250Open, true));
            }

            // asOf 落在 bar 250 内部（= openTime）：排除该 bar 及其事件
            String asOfInside = java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")
                    .withZone(java.time.ZoneOffset.UTC).format(bar250Open);
            MvcResult inside = postSessionMvc(token, sessionJson(instrumentId, 2000, defaultCaps(),
                    historyStart, asOfInside,
                    artifactStudy("trend", artifactId, "{\"factor\":6.0}"),
                    indicatorStudy("ma", smaPublicId, "{\"n\":5}")), null);
            assertThat(inside.getResponse().getStatus()).isEqualTo(201);
            tools.jackson.databind.JsonNode snapC = JSON.readTree(inside.getResponse().getContentAsString());
            assertThat(snapC.path("candles").size()).isEqualTo(250);
            assertThat(snapC.path("candles")).isEqualTo(prefix(snapA.path("candles"), 250));
            for (tools.jackson.databind.JsonNode event : snapC.path("studies").get(0).path("events")) {
                assertThat(event.path("anchorTime").asString()).isNotEqualTo(asOfInside);
            }

            // asOf 在未来 → 400
            String future = java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss'Z'")
                    .withZone(java.time.ZoneOffset.UTC).format(Instant.now().plusSeconds(3600));
            postSession(token, sessionJson(instrumentId, 2000, defaultCaps(), historyStart, future,
                    artifactStudy("trend", artifactId, "{}")), null)
                    .andExpect(status().isBadRequest());

            // 没有任何 bar 满足 → 422 HISTORICAL_VERSION_UNAVAILABLE
            MvcResult none = postSessionMvc(token, sessionJson(instrumentId, 2000, defaultCaps(),
                    historyStart, "2020-01-01T00:00:00Z",
                    artifactStudy("trend", artifactId, "{}")), null);
            assertThat(none.getResponse().getStatus()).isEqualTo(422);
            assertThat(JSON.readTree(none.getResponse().getContentAsString()).path("code").asString())
                    .isEqualTo("HISTORICAL_VERSION_UNAVAILABLE");

            deleteSessionQuietly(token, sessionA);
        } finally {
            deleteIndicatorQuietly(token, smaPublicId);
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_historyStartNotAnExistingBar_422() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            MvcResult result = postSessionMvc(token, sessionJson(instrumentId, 30, defaultCaps(),
                    "2026-11-25T00:03:33Z", null,
                    artifactStudy("trend", artifactId, "{}")), null);
            assertThat(result.getResponse().getStatus()).isEqualTo(422);
            assertThat(JSON.readTree(result.getResponse().getContentAsString()).path("code").asString())
                    .isEqualTo("HISTORICAL_VERSION_UNAVAILABLE");
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    @Test
    void createSession_unknownInstrument_404_andUnsupportedMode_422() throws Exception {
        String instrumentId = "BINANCE:SPOT:CS" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        String token = loginAccessToken();
        String artifactId = artifactIdOf(compileArtifact(token));
        try {
            postSession(token, sessionJson("BINANCE:SPOT:NOPE" + UUID.randomUUID().toString().substring(0, 4),
                    50, defaultCaps(), null, null, artifactStudy("trend", artifactId, "{}")), null)
                    .andExpect(status().isNotFound());
            Map<String, Object> body =
                    baseSession(instrumentId, 50, defaultCaps(), null, null, artifactStudy("trend", artifactId, "{}"));
            body.put("mode", "preview");
            postSession(token, JSON.writeValueAsString(body), null)
                    .andExpect(status().isUnprocessableEntity());
        } finally {
            cleanupInstrument(instrumentId, seeded);
        }
    }

    // ------------------------------------------------------------------
    // 会话请求装配

    private static Map<String, Object> baseSession(
            String instrumentId, Integer limit, List<String> caps, String historyStart, String asOf,
            Map<String, Object>... studies) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", limit);
        body.put("rendererCapabilities", caps);
        if (historyStart != null) {
            body.put("historyStart", historyStart);
        }
        if (asOf != null) {
            body.put("asOf", asOf);
        }
        body.put("studies", List.of(studies));
        return body;
    }

    private static String sessionJson(
            String instrumentId, Integer limit, List<String> caps, String historyStart, String asOf,
            Map<String, Object>... studies) {
        return JSON.writeValueAsString(
                baseSession(instrumentId, limit, caps, historyStart, asOf, studies));
    }

    private static List<String> defaultCaps() {
        return List.of("line", "segments", "fillBetween", "marker", "histogram");
    }

    private static Map<String, Object> artifactStudy(String instanceId, String artifactId, String paramsJson) {
        Map<String, Object> study = new LinkedHashMap<>();
        study.put("instanceId", instanceId);
        Map<String, Object> ref = new LinkedHashMap<>();
        ref.put("kind", "artifact");
        ref.put("artifactId", artifactId);
        study.put("sourceRef", ref);
        study.put("params", JSON.readValue(paramsJson, Map.class));
        study.put("paneId", "main");
        return study;
    }

    private static Map<String, Object> indicatorStudy(String instanceId, String publicId, String paramsJson) {
        Map<String, Object> study = new LinkedHashMap<>();
        study.put("instanceId", instanceId);
        Map<String, Object> ref = new LinkedHashMap<>();
        ref.put("kind", "indicator");
        ref.put("publicId", publicId);
        study.put("sourceRef", ref);
        study.put("params", JSON.readValue(paramsJson, Map.class));
        study.put("paneId", "main");
        return study;
    }

    private static Map<String, Object> strategyStudy(String instanceId, String publicId) {
        Map<String, Object> study = new LinkedHashMap<>();
        study.put("instanceId", instanceId);
        Map<String, Object> ref = new LinkedHashMap<>();
        ref.put("kind", "strategy");
        ref.put("publicId", publicId);
        study.put("sourceRef", ref);
        study.put("params", Map.of());
        study.put("paneId", "main");
        return study;
    }

    private static tools.jackson.databind.JsonNode prefix(tools.jackson.databind.JsonNode array, int count) {
        tools.jackson.databind.json.JsonMapper mapper = tools.jackson.databind.json.JsonMapper.builder().build();
        tools.jackson.databind.node.ArrayNode out = tools.jackson.databind.node.JsonNodeFactory.instance.arrayNode();
        for (int i = 0; i < count; i++) {
            out.add(array.get(i));
        }
        return out;
    }

    private static tools.jackson.databind.JsonNode filterByTime(
            tools.jackson.databind.JsonNode array, Instant cutoff, boolean inclusive) {
        tools.jackson.databind.json.JsonMapper mapper = tools.jackson.databind.json.JsonMapper.builder().build();
        tools.jackson.databind.node.ArrayNode out = tools.jackson.databind.node.JsonNodeFactory.instance.arrayNode();
        for (tools.jackson.databind.JsonNode item : array) {
            Instant t = Instant.parse(item.path("t").asString(item.path("anchorTime").asString("")));
            if (inclusive ? !t.isAfter(cutoff) : t.isBefore(cutoff)) {
                out.add(item);
            }
        }
        return out;
    }

    // ------------------------------------------------------------------
    // HTTP helpers

    private MvcResult compileArtifact(String token) throws Exception {
        return postCompile(token, compileBody("strategy", "python", REFERENCE_SOURCE))
                .andReturn();
    }

    private static String artifactIdOf(MvcResult result) throws Exception {
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private org.springframework.test.web.servlet.ResultActions postCompile(
            String token, String body) throws Exception {
        return mockMvc.perform(post("/api/v1/chart-studies/compile")
                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body));
    }

    private org.springframework.test.web.servlet.ResultActions postSession(
            String token, String body, String idempotencyKey) throws Exception {
        var request = post("/api/v1/chart-studies/sessions")
                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                .contentType(MediaType.APPLICATION_JSON)
                .content(body);
        if (idempotencyKey != null) {
            request.header("Idempotency-Key", idempotencyKey);
        }
        return mockMvc.perform(request);
    }

    private MvcResult postSessionMvc(String token, String body, String idempotencyKey) throws Exception {
        return postSession(token, body, idempotencyKey).andReturn();
    }

    private MvcResult getSessionSnapshot(String token, String sessionId) throws Exception {
        return mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andReturn();
    }

    private void deleteSessionQuietly(String token, String sessionId) {
        if (sessionId == null || sessionId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(delete("/api/v1/chart-studies/sessions/" + sessionId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().is(204));
        } catch (Exception ignored) {
            // cleanup best-effort
        }
    }

    private String createIndicator(String token, int warmup) throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/custom-indicators")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"name\":\"SMA\",\"sourceText\":"
                                                + jsonString(String.format(SMA_SOURCE_TMPL, warmup)) + "}"))
                        .andExpect(status().isCreated())
                        .andExpect(jsonPath("$.status").value("ACTIVE"))
                        .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("publicId").asString();
    }

    private void deleteIndicatorQuietly(String token, String publicId) {
        if (publicId == null || publicId.isBlank()) {
            return;
        }
        try {
            mockMvc.perform(delete("/api/v1/custom-indicators/" + publicId)
                            .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                    .andExpect(status().isNoContent());
        } catch (Exception ignored) {
            // cleanup best-effort
        }
    }

    // ------------------------------------------------------------------
    // 种子数据

    /** CRYPTO 标的 + 5 分钟 K 线。OHLC 生成与 R1 测试工具 generate_dataset 同构（rise/冲顶/回落/下跌/探底/反弹循环），保证趋势翻转与形态事件稳定出现。 */
    private List<Candle> seedCryptoInstrumentAndCandles(String instrumentId, int count) {
        Instant now = Instant.parse("2026-11-20T00:00:00Z");
        instrumentRepository.save(
                new Instrument(
                        instrumentId,
                        AssetClass.CRYPTO,
                        "BINANCE",
                        instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                        "Chart Studies Test",
                        "BTC",
                        "USDT",
                        "SPOT",
                        "ACTIVE",
                        now,
                        now));
        Instant base = Instant.parse("2026-11-25T00:00:00Z");
        List<double[]> rows = generateOhlc(count, 20261127L);
        List<Candle> candles = new ArrayList<>(count);
        for (int i = 0; i < count; i++) {
            double[] row = rows.get(i);
            Instant openTime = base.plusSeconds(i * 300L);
            candles.add(
                    new Candle(
                            instrumentId,
                            "BINANCE",
                            "5m",
                            openTime,
                            BigDecimal.valueOf(row[0]),
                            BigDecimal.valueOf(row[1]),
                            BigDecimal.valueOf(row[2]),
                            BigDecimal.valueOf(row[3]),
                            BigDecimal.valueOf(row[4]),
                            "TEST",
                            openTime.plusSeconds(300),
                            now));
        }
        return candleRepository.saveAll(candles);
    }

    /**
     * 与 runtime/python/tests/chart_testkit.py generate_dataset 同构的确定性 OHLC 生成器
     * （java.util.Random 驱动，逐分支等价移植）。
     *
     * @return 每行 {open, high, low, close, volume}
     */
    private static List<double[]> generateOhlc(int count, long seed) {
        Random rng = new Random(seed);
        double price = 100.0;
        String phase = "rise";
        int left = 18 + rng.nextInt(7);
        double drift = 0.16 + rng.nextDouble() * 0.10;
        double crashStep = 1.35 + rng.nextDouble() * 0.20;
        double[] transitionHighs = new double[6];
        double[] transitionLows = new double[6];
        List<double[]> rows = new ArrayList<>(count);
        while (rows.size() < count) {
            double baseVolume = 900.0 + rng.nextDouble() * 600.0 - 250.0;
            double open = price;
            double close;
            double high;
            double low;
            double volume;
            switch (phase) {
                case "rise" -> {
                    close = open + drift + (rng.nextDouble() * 0.44 - 0.22);
                    high = Math.max(open, close) + (rng.nextDouble() * 0.27 + 0.08);
                    low = Math.min(open, close) - (rng.nextDouble() * 0.20 + 0.05);
                    volume = baseVolume * (rng.nextDouble() < 0.3 ? 1.0 + rng.nextDouble() * 1.2 : 1.0);
                    price = close;
                    left--;
                    if (left <= 0) {
                        // 冲顶长上影：newHighEnd + 巨量（volDown 路径），附近 6 根过渡高点
                        double spikeHigh = price + (rng.nextDouble() * 0.8 + 2.6);
                        high = spikeHigh;
                        low = open - (rng.nextDouble() * 0.2 + 0.1);
                        close = open - (rng.nextDouble() * 0.25 + 0.25);
                        price = close;
                        volume = baseVolume * (4.0 + rng.nextDouble() * 2.0);
                        for (int j = 0; j < 6; j++) {
                            transitionHighs[j] = spikeHigh - (0.35 + rng.nextDouble() * 0.25) * (j + 1);
                        }
                        phase = "crash";
                        left = 6;
                    }
                }
                case "crash" -> {
                    close = open - crashStep + (rng.nextDouble() * 0.36 - 0.18);
                    high =
                            left > 1
                                    ? transitionHighs[6 - left]
                                    : Math.max(open, close) + (rng.nextDouble() * 0.15 + 0.05);
                    high = Math.max(high, close + 0.02);
                    low = Math.min(open, close) - (rng.nextDouble() * 0.2 + 0.1);
                    volume = baseVolume * (1.6 + rng.nextDouble() * 1.4);
                    price = close;
                    left--;
                    if (left <= 0) {
                        phase = "fall";
                        left = 16 + rng.nextInt(7);
                        drift = 0.16 + rng.nextDouble() * 0.10;
                    }
                }
                case "fall" -> {
                    close = open - drift - (rng.nextDouble() * 0.4 - 0.2);
                    high = Math.max(open, close) + (rng.nextDouble() * 0.2 + 0.05);
                    low = Math.min(open, close) - (rng.nextDouble() * 0.22 + 0.08);
                    volume = baseVolume * (rng.nextDouble() < 0.3 ? 1.0 + rng.nextDouble() * 1.2 : 1.0);
                    price = close;
                    left--;
                    if (left <= 0) {
                        // 探底长下影：newLowEnd + 巨量（volUp 路径），附近 6 根过渡低点
                        double spikeLow = price - (rng.nextDouble() * 0.8 + 2.6);
                        low = spikeLow;
                        high = open + (rng.nextDouble() * 0.2 + 0.1);
                        close = open + (rng.nextDouble() * 0.25 + 0.25);
                        price = close;
                        volume = baseVolume * (4.5 + rng.nextDouble() * 2.0);
                        for (int j = 0; j < 6; j++) {
                            transitionLows[j] = spikeLow + (0.35 + rng.nextDouble() * 0.25) * (j + 1);
                        }
                        phase = "rally";
                        left = 6;
                    }
                }
                case "rally" -> {
                    close = open + crashStep - (rng.nextDouble() * 0.36 - 0.18);
                    low =
                            left > 1
                                    ? transitionLows[6 - left]
                                    : Math.min(open, close) - (rng.nextDouble() * 0.15 + 0.05);
                    low = Math.min(low, close - 0.02);
                    high = Math.max(open, close) + (rng.nextDouble() * 0.2 + 0.1);
                    volume = baseVolume * (1.6 + rng.nextDouble() * 1.4);
                    price = close;
                    left--;
                    if (left <= 0) {
                        phase = "rise";
                        left = 16 + rng.nextInt(7);
                        drift = 0.16 + rng.nextDouble() * 0.10;
                    }
                }
                default -> throw new IllegalStateException(phase);
            }
            rows.add(new double[] {open, high, low, close, volume});
        }
        return rows;
    }

    private void cleanupInstrument(String instrumentId, List<Candle> seeded) {
        candleRepository.deleteAllInBatch(seeded);
        instrumentRepository.findByInstrumentId(instrumentId).ifPresent(instrumentRepository::delete);
    }

    // ------------------------------------------------------------------
    // 公共 helpers（与 CustomIndicatorApiTest 同风格）

    private static String compileBody(String studyKind, String language, String sourceText) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", studyKind);
        body.put("language", language);
        body.put("sourceText", sourceText);
        return JSON.writeValueAsString(body);
    }

    private String registerAndLogin() throws Exception {
        String email = "cs-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        mockMvc.perform(
                        post("/api/v1/auth/register")
                                .contentType(MediaType.APPLICATION_JSON)
                                .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isCreated());
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                        .andExpect(status().isOk())
                        .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }

    private String loginAccessToken() throws Exception {
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/login")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + SEED_EMAIL + "\",\"password\":\""
                                                + SEED_PASSWORD + "\"}"))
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
                case '\r' -> sb.append("\\r");
                case '\t' -> sb.append("\\t");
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

    private static String loadReferenceSource() {
        java.nio.file.Path[] candidates =
                new java.nio.file.Path[] {
                    java.nio.file.Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py"),
                    java.nio.file.Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py"),
                    java.nio.file.Path.of("..", "..", "runtime", "python", "tradepulse_runtime", "chart_scripts",
                            "supertrend_special_patterns.py")
                };
        for (java.nio.file.Path candidate : candidates) {
            if (java.nio.file.Files.exists(candidate)) {
                try {
                    return java.nio.file.Files.readString(candidate, java.nio.charset.StandardCharsets.UTF_8);
                } catch (Exception ex) {
                    throw new IllegalStateException("failed to read reference chart script", ex);
                }
            }
        }
        throw new IllegalStateException("reference chart script not found");
    }
}
