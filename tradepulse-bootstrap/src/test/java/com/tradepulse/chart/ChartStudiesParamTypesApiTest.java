package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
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
 * P0：参数模型支持 bool / enum / color —— 建会话时透传、快照按真实类型回显、非法值被拒绝。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesParamTypesApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    /** 声明 bool / enum / color / int 四种参数的脚本：参数值决定线的取值。 */
    private static final String PARAM_SCRIPT = """
            META = {
                "schemaVersion": 2,
                "kind": "indicator",
                "name": "param types demo",
                "overlay": False,
                "warmup": 1,
                "params": [
                    {"key": "showLevels", "type": "bool", "default": False},
                    {"key": "style", "type": "enum", "options": ["Colored", "Monochrome"], "default": "Colored"},
                    {"key": "bullColor", "type": "color", "default": "#00b883"},
                    {"key": "length", "type": "int", "default": 3, "min": 1, "max": 10},
                    {"key": "htf", "type": "timeframe", "default": ""},
                ],
                "series": [{"id": "v", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],
                "fills": [],
                "events": [],
                "capabilities": ["line"],
            }

            def init(params):
                return {"n": 0}

            def step(ctx, state):
                params = ctx["params"]
                value = 1.0 if params["showLevels"] else 0.0
                if params["style"] == "Monochrome":
                    value += 10.0
                state["n"] += 1
                ops = [{"op": "point", "layer": "v", "value": value, "segment": None}]
                return {"state": state, "ops": ops}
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
    void sessionEchoesBoolEnumAndColorParamsWithRealTypes() throws Exception {
        String token = loginAccessToken();
        String instrumentId = "BINANCE:SPOT:PT" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 40);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String artifactId = compile(token);

        JsonNode snapshot = createSession(token, instrumentId, artifactId,
                Map.of("showLevels", true, "style", "Monochrome", "bullColor", "#00b883", "length", 4, "htf", "15m"));
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));

        JsonNode params = snapshot.path("studies").get(0).path("params");
        assertThat(params.path("showLevels").isBoolean()).isTrue();
        assertThat(params.path("showLevels").asBoolean()).isTrue();
        assertThat(params.path("style").asString()).isEqualTo("Monochrome");
        assertThat(params.path("bullColor").asString()).isEqualTo("#00B883");
        assertThat(params.path("length").asInt()).isEqualTo(4);
        // timeframe 参数：透传字面量，缺省为空串（跟随图表）
        assertThat(params.path("htf").asString()).isEqualTo("15m");
        // 参数参与计算：Monochrome + showLevels=true → 末根值为 11
        JsonNode lastSeries = snapshot.path("studies").get(0).path("series").get(0).path("points");
        assertThat(lastSeries.get(lastSeries.size() - 1).path("v").asDouble()).isEqualTo(11.0);
    }

    @Test
    void defaultsAreEchoedWhenParamsOmitted() throws Exception {
        String token = loginAccessToken();
        String instrumentId = "BINANCE:SPOT:PU" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String artifactId = compile(token);
        JsonNode snapshot = createSession(token, instrumentId, artifactId, null);
        String sessionId = snapshot.path("sessionId").asString();
        cleanups.add(() -> deleteSessionQuietly(token, sessionId));
        JsonNode params = snapshot.path("studies").get(0).path("params");
        assertThat(params.path("showLevels").asBoolean()).isFalse();
        assertThat(params.path("style").asString()).isEqualTo("Colored");
        assertThat(params.path("bullColor").asString()).isEqualTo("#00B883");
        assertThat(params.path("length").asInt()).isEqualTo(3);
        assertThat(params.path("htf").asString()).isEmpty();
    }

    @Test
    void invalidEnumAndColorValuesAreRejected() throws Exception {
        String token = loginAccessToken();
        String instrumentId = "BINANCE:SPOT:PV" + UUID.randomUUID().toString().substring(0, 8);
        List<Candle> seeded = seedCryptoInstrumentAndCandles(instrumentId, 30);
        cleanups.add(() -> cleanupInstrument(instrumentId, seeded));
        String artifactId = compile(token);

        assertBadParam(token, instrumentId, artifactId, Map.of("style", "Colorful"), "style");
        assertBadParam(token, instrumentId, artifactId, Map.of("bullColor", "green"), "bullColor");
        assertBadParam(token, instrumentId, artifactId, Map.of("showLevels", "yes"), "showLevels");
        assertBadParam(token, instrumentId, artifactId, Map.of("htf", "1.5h"), "htf");
    }

    // ------------------------------------------------------------------
    // helpers

    private void assertBadParam(
            String token, String instrumentId, String artifactId, Map<String, Object> params, String key)
            throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(sessionBody(instrumentId, artifactId, params))))
                .andExpect(status().isBadRequest())
                .andReturn();
        JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
        assertThat(body.path("code").asString()).isEqualTo("VALIDATION_ERROR");
        assertThat(body.path("message").asString()).contains(key);
    }

    private String compile(String token) throws Exception {
        MvcResult compiled = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(Map.of(
                                "schemaVersion", 2,
                                "studyKind", "indicator",
                                "language", "python",
                                "sourceText", PARAM_SCRIPT))))
                .andExpect(status().is2xxSuccessful())
                .andReturn();
        return JSON.readTree(compiled.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private JsonNode createSession(
            String token, String instrumentId, String artifactId, Map<String, Object> params)
            throws Exception {
        MvcResult created = mockMvc.perform(post("/api/v1/chart-studies/sessions")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(JSON.writeValueAsString(sessionBody(instrumentId, artifactId, params))))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(created.getResponse().getContentAsString());
    }

    private static Map<String, Object> sessionBody(
            String instrumentId, String artifactId, Map<String, Object> params) {
        Map<String, Object> study = new LinkedHashMap<>();
        study.put("instanceId", "s0");
        study.put("sourceRef", Map.of("kind", "artifact", "artifactId", artifactId));
        study.put("paneId", "main");
        if (params != null) {
            study.put("params", params);
        }
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("instrumentId", instrumentId);
        body.put("interval", "5m");
        body.put("mode", "confirmed");
        body.put("limit", 20);
        body.put("rendererCapabilities", List.of("line", "segments", "marker"));
        body.put("studies", List.of(study));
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
