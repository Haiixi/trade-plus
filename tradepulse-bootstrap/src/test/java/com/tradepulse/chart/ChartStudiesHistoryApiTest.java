package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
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
import java.util.Set;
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

import com.tradepulse.chart.service.ChartStudyService;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;

import tools.jackson.databind.JsonNode;

/**
 * AC-07 历史翻页：{@code POST /sessions/{id}/history}。
 *
 * <p>约定（API 文档「历史翻页与释放」）：首次用 {@code snapshotToken + beforeExclusive}，
 * 后续用同一 token 与上一次的 {@code cursor}；返回 {@code [fromInclusive,toExclusive)}
 * 内的 bar、点与事件；到达历史起点 {@code nextCursor=null}；token 绑定
 * sessionId/epoch/revision，过期返回 410。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesHistoryApiTest extends ChartWsTestSupport {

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
    void historyPagesBackToTheStartWithCursor() throws Exception {
        String instrumentId = "BINANCE:SPOT:CH" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 120);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);

        JsonNode snapshot = createSession(token, sessionJson(instrumentId, 40, null, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String snapshotToken = snapshot.path("snapshotToken").asString();
        assertThat(snapshot.path("candles").size()).isEqualTo(40);
        // 发布窗口之前还有 bar → hasMore=true
        assertThat(snapshot.path("page").path("hasMore").asBoolean()).isTrue();
        String firstPublishedOpen = snapshot.path("candles").get(0).path("openTime").asString();
        assertThat(firstPublishedOpen).isEqualTo(seeded.get(80).getOpenTime().toString());

        // 第 1 页：发布窗口之前的 40 根
        JsonNode page1 = history(token, sessionId, historyBody(snapshotToken, firstPublishedOpen, null, 40));
        assertThat(page1.path("sessionId").asString()).isEqualTo(sessionId);
        assertThat(page1.path("range").path("toExclusive").asString()).isEqualTo(firstPublishedOpen);
        assertThat(page1.path("range").path("fromInclusive").asString())
                .isEqualTo(seeded.get(40).getOpenTime().toString());
        assertThat(page1.path("candles").size()).isEqualTo(40);
        assertThat(page1.path("nextCursor").asString()).isNotBlank();
        assertPageInvariants(page1, firstPublishedOpen);

        // 第 2 页：游标续翻到历史起点
        JsonNode page2 = history(token, sessionId,
                historyBody(snapshotToken, null, page1.path("nextCursor").asString(), 40));
        assertThat(page2.path("candles").size()).isEqualTo(40);
        assertThat(page2.path("range").path("fromInclusive").asString())
                .isEqualTo(seeded.get(0).getOpenTime().toString());
        assertThat(page2.path("nextCursor").isNull() || page2.path("nextCursor").isMissingNode()).isTrue();
        assertPageInvariants(page2, seeded.get(40).getOpenTime().toString());

        // 两页拼起来正好是 [bar0..bar79]，与发布窗口 [bar80..bar119] 不重叠
        List<String> times = new ArrayList<>();
        page2.path("candles").forEach(row -> times.add(row.path("openTime").asString()));
        page1.path("candles").forEach(row -> times.add(row.path("openTime").asString()));
        assertThat(times).hasSize(80).doesNotHaveDuplicates();
        assertThat(times.get(0)).isEqualTo(seeded.get(0).getOpenTime().toString());
        assertThat(times.get(times.size() - 1)).isEqualTo(seeded.get(79).getOpenTime().toString());

        // 到达起点后再请求：空页 + nextCursor=null（客户端据此停止）
        JsonNode exhausted = history(token, sessionId,
                historyBody(snapshotToken, seeded.get(0).getOpenTime().toString(), null, 40));
        assertThat(exhausted.path("candles").size()).isZero();
        assertThat(exhausted.path("nextCursor").isNull()).isTrue();
    }

    @Test
    void historyPointsAndEventsStayInsideThePage() throws Exception {
        String instrumentId = "BINANCE:SPOT:CH" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 160);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        JsonNode snapshot = createSession(token, sessionJson(instrumentId, 60, null, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String tokenText = snapshot.path("snapshotToken").asString();
        String firstPublishedOpen = snapshot.path("candles").get(0).path("openTime").asString();

        JsonNode page = history(token, sessionId, historyBody(tokenText, firstPublishedOpen, null, 60));
        assertThat(page.path("studies").size()).isEqualTo(1);
        JsonNode study = page.path("studies").get(0);
        assertThat(study.path("instanceId").asString()).isEqualTo("trend");
        // 三条声明序列都有 points 映射（bull/bear/hl2）
        assertThat(study.path("points").has("bull")).isTrue();
        assertThat(study.path("points").has("bear")).isTrue();
        assertThat(study.path("points").has("hl2")).isTrue();
        String from = page.path("range").path("fromInclusive").asString();
        String to = page.path("range").path("toExclusive").asString();
        for (String seriesId : List.of("bull", "bear", "hl2")) {
            for (JsonNode point : study.path("points").path(seriesId)) {
                String t = point.path("t").asString();
                assertThat(t.compareTo(from) >= 0 && t.compareTo(to) < 0)
                        .as("point %s at %s must be inside [%s,%s)", seriesId, t, from, to)
                        .isTrue();
            }
        }
        for (JsonNode event : study.path("events")) {
            String anchor = event.path("anchorTime").asString();
            assertThat(anchor.compareTo(from) >= 0 && anchor.compareTo(to) < 0)
                    .as("event anchor %s must be inside the page", anchor)
                    .isTrue();
        }
        // 页内不带画线对象（对象层属 AC-08/09）
        assertThat(study.path("objects").isArray()).isTrue();
        assertThat(study.path("objects").size()).isZero();
    }

    @Test
    void historyRejectsStaleTokenBadCursorAndConflictingBounds() throws Exception {
        String instrumentId = "BINANCE:SPOT:CH" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 60);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        JsonNode snapshot = createSession(token, sessionJson(instrumentId, 30, null, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        String firstPublishedOpen = snapshot.path("candles").get(0).path("openTime").asString();

        // token 不匹配 → 410 SNAPSHOT_EXPIRED
        MvcResult staleResult = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/history")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(historyBody("wrong-token", firstPublishedOpen, null, 10)))
                .andExpect(status().isGone())
                .andReturn();
        JsonNode stale = JSON.readTree(staleResult.getResponse().getContentAsString());
        assertThat(stale.path("code").asString()).isEqualTo("SNAPSHOT_EXPIRED");
        assertThat(stale.path("retryable").asBoolean()).isTrue();

        // cursor 与 beforeExclusive 互斥 → 400
        String snapshotToken = snapshot.path("snapshotToken").asString();
        assertThat(historyStatus(token, sessionId,
                historyBody(snapshotToken, firstPublishedOpen, "cur_abc", 10))).isEqualTo(400);
        // 两者都缺 → 400
        assertThat(historyStatus(token, sessionId, historyBody(snapshotToken, null, null, 10)))
                .isEqualTo(400);
        // 游标不可解析 → 400
        assertThat(historyStatus(token, sessionId, historyBody(snapshotToken, null, "not-a-cursor", 10)))
                .isEqualTo(400);
        // schemaVersion 非 2 → 400
        assertThat(historyStatus(token, sessionId,
                "{\"schemaVersion\":3,\"snapshotToken\":\"" + snapshotToken
                        + "\",\"beforeExclusive\":\"" + firstPublishedOpen + "\",\"limit\":10}"))
                .isEqualTo(400);
        // 越界 limit → 400
        assertThat(historyStatus(token, sessionId,
                historyBody(snapshotToken, firstPublishedOpen, null, 2001))).isEqualTo(400);
    }

    @Test
    void historyOfAnotherUsersSessionIs404() throws Exception {
        String instrumentId = "BINANCE:SPOT:CH" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 40);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String ownerToken = loginAccessToken();
        String artifactId = compileReferenceArtifact(ownerToken);
        JsonNode snapshot = createSession(ownerToken, sessionJson(instrumentId, 20, null, null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(ownerToken, sessionId));

        String otherEmail = "history-other-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        String otherToken = registerAndLogin(otherEmail);
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/history")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + otherToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(historyBody(snapshot.path("snapshotToken").asString(),
                                snapshot.path("candles").get(0).path("openTime").asString(), null, 10)))
                .andExpect(status().isNotFound())
                .andReturn();
        assertThat(JSON.readTree(result.getResponse().getContentAsString()).path("code").asString())
                .isEqualTo("NOT_FOUND");
    }

    @Test
    void snapshotHasMoreIsFalseWhenTheWholeHistoryIsAlreadyPublished() throws Exception {
        String instrumentId = "BINANCE:SPOT:CH" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 40);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileReferenceArtifact(token);
        // limit=40 且行情只有 40 根：发布窗口已覆盖全部历史 → hasMore=false
        JsonNode snapshot = createSession(token, sessionJson(instrumentId, 40,
                seeded.get(0).getOpenTime().toString(), null,
                artifactStudy("trend", artifactId, "{\"factor\":6.0}")));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        assertThat(snapshot.path("candles").size()).isEqualTo(40);
        assertThat(snapshot.path("page").path("hasMore").asBoolean()).isFalse();
    }

    @Test
    void filterHistoryPageObjectsDropsCurrentStateAndOutOfRangeObjects() {
        Instant from = Instant.parse("2026-11-01T05:00:00Z");
        Instant to = Instant.parse("2026-11-01T10:00:00Z");

        List<Map<String, Object>> raw = List.of(
                Map.of("id", "prev:day:high:2026-11-01", "type", "prevDayHigh",
                        "invalidateTime", "2026-11-01T06:00:00Z"),
                Map.of("id", "prev:week:high:2026-W44", "type", "prevWeekHigh",
                        "anchorTime", "2026-11-01T06:00:00Z", "meta", Map.of("pointOnly", true)),
                Map.of("id", "prev:month:high:2026-11", "type", "prevMonthHigh",
                        "invalidateTime", "2026-11-01T06:00:00Z"),
                Map.of("id", "lookahead:prev:day:high", "type", "prevDayHighPreview",
                        "invalidateTime", "2026-11-01T06:00:00Z"),
                Map.of("id", "ob:bull:1", "type", "orderBlock",
                        "invalidateTime", "2026-11-01T07:00:00Z"),
                Map.of("id", "fvg:up:1", "type", "fvgUp",
                        "invalidateTime", "2026-11-01T07:00:00Z"),
                Map.of("id", "trailing-high", "type", "swingHigh",
                        "invalidateTime", "2026-11-01T07:00:00Z", "meta", Map.of("trailing", true)),
                Map.of("id", "sw:trailing-meta", "type", "swingLow",
                        "invalidateTime", "2026-11-01T07:00:00Z", "meta", Map.of("trailing", true)),
                Map.of("id", "zone:premium", "type", "premiumZone",
                        "invalidateTime", "2026-11-01T07:00:00Z"),
                Map.of("id", "structure:deleted", "type", "bos", "status", "deleted",
                        "invalidateTime", "2026-11-01T07:00:00Z"),
                Map.of("id", "structure:bos:before", "type", "bos",
                        "anchorTime", "2026-11-01T03:00:00Z", "invalidateTime", "2026-11-01T04:55:00Z"),
                Map.of("id", "structure:bos:atTo", "type", "bos",
                        "anchorTime", "2026-11-01T06:00:00Z", "invalidateTime", "2026-11-01T10:00:00Z"),
                Map.of("id", "structure:bos:open", "type", "bos",
                        "anchorTime", "2026-11-01T06:00:00Z"),
                Map.of("id", "swing-high:before", "type", "swingHigh",
                        "anchorTime", "2026-11-01T04:55:00Z", "meta", Map.of("pointOnly", true)),
                // 以下 4 条为合法页内对象：应保留
                Map.of("id", "structure:bos:inPage", "type", "bos",
                        "anchorTime", "2026-11-01T04:00:00Z", "invalidateTime", "2026-11-01T05:00:00Z"),
                Map.of("id", "structure:choch:inPage", "type", "choch",
                        "anchorTime", "2026-11-01T06:00:00Z", "invalidateTime", "2026-11-01T08:00:00Z"),
                Map.of("id", "equal:high:inPage", "type", "equalHighs",
                        "anchorTime", "2026-11-01T06:30:00Z", "invalidateTime", "2026-11-01T09:55:00Z"),
                Map.of("id", "swing-high:inPage", "type", "swingHigh",
                        "anchorTime", "2026-11-01T07:30:00Z", "meta", Map.of("pointOnly", true)));

        List<Object> filtered = ChartStudyService.filterHistoryPageObjects(raw, from, to);
        List<String> keptIds = filtered.stream()
                .map(obj -> String.valueOf(((Map<?, ?>) obj).get("id")))
                .toList();
        assertThat(keptIds).containsExactly(
                "structure:bos:inPage",
                "structure:choch:inPage",
                "equal:high:inPage",
                "swing-high:inPage");
        assertThat(ChartStudyService.filterHistoryPageObjects(null, from, to)).isEmpty();
        assertThat(ChartStudyService.filterHistoryPageObjects(List.of(), from, to)).isEmpty();
    }

    @Test
    void smcHistoryPageFiltersCurrentStateObjectsAndUsesLookbackOnInitialSession() throws Exception {
        String instrumentId = "BINANCE:SPOT:SH" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedStructuralCandles420(instrumentId);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileSmcArtifact(token);

        Map<String, Object> createBody = new LinkedHashMap<>();
        createBody.put("schemaVersion", 2);
        createBody.put("instrumentId", instrumentId);
        createBody.put("interval", "5m");
        createBody.put("mode", "confirmed");
        createBody.put("limit", 120);
        createBody.put("rendererCapabilities",
                List.of("line", "segments", "fillBetween", "marker", "objects", "barColor"));
        Map<String, Object> params = new LinkedHashMap<>();
        params.put("swingLength", 5);
        params.put("internalLength", 2);
        params.put("maxOrderBlocks", 6);
        params.put("showSwingsPoints", true);
        params.put("showDailyLevels", true);
        params.put("showWeeklyLevels", true);
        params.put("showMonthlyLevels", true);
        params.put("showZones", true);
        params.put("showFvgs", true);
        params.put("showStrongWeak", true);
        params.put("showInternalOb", true);
        params.put("showSwingOb", true);
        createBody.put("studies", List.of(Map.of(
                "instanceId", "smc",
                "sourceRef", Map.of("kind", "artifact", "artifactId", artifactId),
                "paneId", "main",
                "params", params)));

        JsonNode snapshot = createSession(token, JSON.writeValueAsString(createBody));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        // 对象型会话未钉 historyStart 时加载超过 limit + warmup 的回看窗口，而发布窗口保持 limit=120
        assertThat(snapshot.path("candles").size()).isEqualTo(120);
        assertThat(snapshot.path("historyStart").asString())
                .isEqualTo(seeded.get(0).getOpenTime().toString());

        String snapshotToken = snapshot.path("snapshotToken").asString();
        String firstPublishedOpen = snapshot.path("candles").get(0).path("openTime").asString();
        JsonNode page = history(token, sessionId, historyBody(snapshotToken, firstPublishedOpen, null, 120));
        assertThat(page.path("candles").size()).isEqualTo(120);

        Instant fromInclusive = Instant.parse(page.path("range").path("fromInclusive").asString());
        Instant toExclusive = Instant.parse(page.path("range").path("toExclusive").asString());
        JsonNode objects = page.path("studies").get(0).path("objects");
        assertThat(objects.isArray()).isTrue();
        assertThat(objects.size()).isGreaterThan(0);

        Set<String> excludedZones = Set.of("premiumZone", "discountZone", "equilibrium");
        for (JsonNode obj : objects) {
            String id = obj.path("id").asString("");
            String type = obj.path("type").asString("");
            assertThat(type)
                    .as("history page must not leak current-state object type: id=%s type=%s", id, type)
                    .doesNotStartWith("prev")
                    .doesNotStartWith("fvg")
                    .isNotEqualTo("orderBlock")
                    .isNotIn(excludedZones);
            assertThat(id)
                    .as("history page must not leak current-state object id: %s", id)
                    .doesNotStartWith("trailing-")
                    .doesNotStartWith("zone:")
                    .doesNotStartWith("prev:")
                    .doesNotStartWith("lookahead:prev:");
            assertThat(obj.path("meta").path("trailing").asBoolean(false)).isFalse();

            boolean pointOnly = obj.path("meta").path("pointOnly").asBoolean(false);
            String timeField = pointOnly ? "anchorTime" : "invalidateTime";
            String rawTime = obj.path(timeField).asString("");
            assertThat(rawTime).as("object %s must carry %s", id, timeField).isNotBlank();
            Instant ts = Instant.parse(rawTime);
            assertThat(!ts.isBefore(fromInclusive) && ts.isBefore(toExclusive))
                    .as("object %s (%s=%s) must fall within [%s, %s)", id, timeField, ts, fromInclusive, toExclusive)
                    .isTrue();
        }
    }

    // ------------------------------------------------------------------
    // helpers

    private List<Candle> seedStructuralCandles420(String instrumentId) {
        instrumentRepository.save(new Instrument(
                instrumentId,
                AssetClass.CRYPTO,
                "BINANCE",
                instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                "SMC History Test",
                "BTC",
                "USDT",
                "SPOT",
                "ACTIVE",
                Instant.parse("2026-11-01T00:00:00Z"),
                Instant.parse("2026-11-01T00:00:00Z")));
        List<double[]> segments = new ArrayList<>();
        // 3 段结构（各 32 + 108 = 140 根，共 420 根 = 35 小时，跨越日线边界，每页都有结构突破）
        segments.add(new double[] {120.0, 32, 0.0});
        segments.addAll(smcStructurePattern(120.0));
        segments.add(new double[] {130.0, 32, 0.0});
        segments.addAll(smcStructurePattern(130.0));
        segments.add(new double[] {140.0, 32, 0.0});
        segments.addAll(smcStructurePattern(140.0));

        Instant openTime = Instant.parse("2026-11-01T00:00:00Z");
        Instant now = Instant.parse("2026-11-20T00:00:00Z");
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
                Instant barOpen = openTime.plusSeconds(index * 300L);
                candles.add(new Candle(
                        instrumentId,
                        "BINANCE",
                        "5m",
                        barOpen,
                        BigDecimal.valueOf(open),
                        BigDecimal.valueOf(high),
                        BigDecimal.valueOf(low),
                        BigDecimal.valueOf(close),
                        BigDecimal.valueOf(10.0),
                        "TEST",
                        barOpen.plusSeconds(300),
                        now));
                price = close;
                index++;
            }
        }
        return candleRepository.saveAll(candles);
    }

    private static List<double[]> smcStructurePattern(double base) {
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

    private String compileSmcArtifact(String token) throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", loadSmcSource());
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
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

    private void assertPageInvariants(JsonNode page, String toExclusive) {
        String from = page.path("range").path("fromInclusive").asString();
        assertThat(page.path("range").path("toExclusive").asString()).isEqualTo(toExclusive);
        String previous = null;
        for (JsonNode row : page.path("candles")) {
            String t = row.path("openTime").asString();
            assertThat(t.compareTo(from) >= 0 && t.compareTo(toExclusive) < 0)
                    .as("bar %s inside [%s,%s)", t, from, toExclusive)
                    .isTrue();
            if (previous != null) {
                assertThat(t.compareTo(previous)).as("bars ascending").isGreaterThan(0);
            }
            previous = t;
            assertThat(row.path("state").asString()).isEqualTo("confirmed");
        }
        assertThat(page.path("epoch").asString()).isNotBlank();
        assertThat(page.path("revision").asLong()).isPositive();
    }

    private JsonNode history(String token, String sessionId, String body) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/history")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString());
    }

    private int historyStatus(String token, String sessionId, String body) throws Exception {
        return mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/history")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(body))
                .andReturn()
                .getResponse()
                .getStatus();
    }

    private static String historyBody(String snapshotToken, String beforeExclusive, String cursor, int limit) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("snapshotToken", snapshotToken);
        if (beforeExclusive != null) {
            body.put("beforeExclusive", beforeExclusive);
        }
        if (cursor != null) {
            body.put("cursor", cursor);
        }
        body.put("limit", limit);
        return JSON.writeValueAsString(body);
    }

    private String compileReferenceArtifact(String token) throws Exception {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", REFERENCE_SOURCE);
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(body)))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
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
            // 清理尽力而为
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
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\",\"displayName\":\"history\"}"))
                .andExpect(status().is2xxSuccessful());
        return login(email, "secret123");
    }
}
