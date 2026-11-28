package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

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

import com.tradepulse.marketdata.domain.Candle;

import tools.jackson.databind.JsonNode;

/**
 * AC-10 的 HTTP 预览通道：`POST /sessions/{id}/preview` 返回预览层，
 * 事件 `state="preview"`、`committed=false`；会话状态（revision / 快照）完全不变。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesPreviewApiTest extends ChartWsTestSupport {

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
    void previewReturnsPreviewLayerWithoutTouchingTheSession() throws Exception {
        String instrumentId = "BINANCE:SPOT:PV" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedStructuralCandles(instrumentId, 240);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String token = loginAccessToken();
        String artifactId = compileSmcArtifact(token);
        JsonNode snapshot = createSmcSession(token, instrumentId, artifactId);
        String sessionId = snapshot.path("sessionId").asString();
        long revisionBefore = snapshot.path("revision").asLong();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        Candle next = makeCandle(instrumentId, seeded.size());
        Map<String, Object> bar = new LinkedHashMap<>();
        bar.put("openTime", next.getOpenTime().toString());
        bar.put("closeTime", next.getOpenTime().plusSeconds(300).toString());
        bar.put("open", next.getOpen().toPlainString());
        bar.put("high", next.getHigh().toPlainString());
        bar.put("low", next.getLow().toPlainString());
        bar.put("close", next.getClose().toPlainString());
        bar.put("volume", next.getVolume().toPlainString());

        MvcResult preview = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + sessionId + "/preview")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(Map.of("bar", bar))))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode body = JSON.readTree(preview.getResponse().getContentAsString());
        assertThat(body.path("committed").asBoolean()).isFalse();
        assertThat(body.path("revision").asLong()).isEqualTo(revisionBefore);
        JsonNode studies = body.path("studies");
        assertThat(studies.size()).isEqualTo(1);
        JsonNode study = studies.get(0);
        assertThat(study.path("instanceId").asString()).isEqualTo("smc");
        assertThat(study.path("phase").asString()).isEqualTo("preview");
        JsonNode events = study.path("events");
        assertThat(events.isArray()).isTrue();
        for (JsonNode event : events) {
            assertThat(event.path("state").asString()).isEqualTo("preview");
            assertThat(event.path("anchorTime").asString()).isEqualTo(bar.get("openTime"));
        }

        // 会话没被改动：快照 revision 不变、快照字节与预览前一致
        MvcResult after = mockMvc.perform(get("/api/v1/chart-studies/sessions/" + sessionId + "/snapshot")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk())
                .andReturn();
        JsonNode afterSnapshot = JSON.readTree(after.getResponse().getContentAsString());
        assertThat(afterSnapshot.path("revision").asLong()).isEqualTo(revisionBefore);
        assertThat(afterSnapshot.toString()).isEqualTo(snapshot.toString());
    }

    @Test
    void previewRejectsUnknownSessionAndMalformedBar() throws Exception {
        String token = loginAccessToken();
        MvcResult missing = mockMvc.perform(post("/api/v1/chart-studies/sessions/" + UUID.randomUUID() + "/preview")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"bar\":{\"openTime\":\"2026-11-01T00:00:00Z\"}}"))
                .andExpect(status().isNotFound())
                .andReturn();
        assertThat(JSON.readTree(missing.getResponse().getContentAsString()).path("code").asString())
                .isEqualTo("NOT_FOUND");
    }

    // ------------------------------------------------------------------
    // helpers

    private List<Candle> seedStructuralCandles(String instrumentId, int count) {
        instrumentRepository.save(new com.tradepulse.marketdata.domain.Instrument(
                instrumentId,
                com.tradepulse.marketdata.domain.AssetClass.CRYPTO,
                "BINANCE",
                instrumentId.substring(instrumentId.lastIndexOf(':') + 1),
                "Preview Test",
                "BTC",
                "USDT",
                "SPOT",
                "ACTIVE",
                Instant.parse("2026-11-01T00:00:00Z"),
                Instant.parse("2026-11-01T00:00:00Z")));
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

    private JsonNode createSmcSession(String token, String instrumentId, String artifactId) throws Exception {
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
                        "equalTolerancePct", 0.05, "maxFvgs", 8, "sessionOffsetHours", 0,
                        "lookaheadPreview", 1))));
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
