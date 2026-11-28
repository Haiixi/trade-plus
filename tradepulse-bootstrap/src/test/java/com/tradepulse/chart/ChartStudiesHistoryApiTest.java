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
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders;

import com.tradepulse.marketdata.domain.Candle;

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

    // ------------------------------------------------------------------
    // helpers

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
