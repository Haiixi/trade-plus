package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import tools.jackson.databind.JsonNode;

/**
 * AC-06 的 Java 侧接线：{@code compile(language=pine)} → Runtime 转译 → 校验转译产物 →
 * 落库并记录原稿摘要。
 *
 * <p>转译器本身由 Python 侧的 ``test_chart_strategy_transpile.py``（含逐根一致性）覆盖；
 * 这里用本地 HTTP 桩替代 Runtime，只验证接线、缓存与诊断映射，保持测试可离线复跑。
 * 桩把寄存器里的 hand-written 策略脚本当作"转译产物"返回。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:${stub.port}",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesPineImportApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";
    private static final HttpServer STUB = startStub();
    private static final String GENERATED = loadReferenceStrategy();

    @Autowired
    private MockMvc mockMvc;

    @DynamicPropertySource
    static void stubPort(DynamicPropertyRegistry registry) {
        registry.add("stub.port", () -> String.valueOf(STUB.getAddress().getPort()));
    }

    @Test
    void pineCompile_transpilesValidatesAndRecordsProvenance() throws Exception {
        String token = loginAccessToken();
        String pine = "//@version=5\nstrategy(\"Pine 原稿\")\nfactor = input.float(6.0, \"factor\")\nplot(close)\n";
        MvcResult created = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(pineBody(pine)))
                .andExpect(status().isCreated())
                .andReturn();
        JsonNode body = JSON.readTree(created.getResponse().getContentAsString());
        assertThat(body.path("language").asString()).isEqualTo("pine");
        assertThat(body.path("generatedLanguage").asString()).isEqualTo("python");
        assertThat(body.path("pineSourceDigest").asString()).hasSize(64);
        assertThat(body.path("artifactId").asString()).isNotBlank();
        // 转译产物（此处为桩返回的 hand-written 脚本）的 META 被校验并落库
        assertThat(body.path("meta").path("kind").asString()).isEqualTo("strategy");
        assertThat(body.path("meta").path("pineSourceDigest").asString()).isEqualTo(body.path("pineSourceDigest").asString());

        // 同一 Pine 原稿再导入 → 命中缓存（200，同一 artifactId）
        MvcResult cached = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(pineBody(pine)))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(JSON.readTree(cached.getResponse().getContentAsString()).path("artifactId").asString())
                .isEqualTo(body.path("artifactId").asString());
    }

    @Test
    void pineTranspileFailure_maps422WithSourceLine() throws Exception {
        String token = loginAccessToken();
        String pine = "//@version=5\nstrategy(\"bad\")\nfoo bar\nplot(close)\n";
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(pineBody(pine)))
                .andExpect(status().isUnprocessableEntity())
                .andReturn();
        JsonNode body = JSON.readTree(result.getResponse().getContentAsString());
        assertThat(body.path("code").asString()).isEqualTo("VALIDATION_FAILED");
        assertThat(body.path("diagnostics").get(0).path("line").asInt()).isEqualTo(3);
    }

    // ------------------------------------------------------------------
    // 桩：/v1/chart-strategy/transpile

    private static HttpServer startStub() {
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/v1/chart-strategy/transpile", ChartStudiesPineImportApiTest::handleTranspile);
            server.start();
            return server;
        } catch (IOException ex) {
            throw new IllegalStateException("cannot start transpiler stub", ex);
        }
    }

    private static void handleTranspile(HttpExchange exchange) throws IOException {
        String request = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
        String response;
        if (request.contains("foo bar")) {
            response = "{\"status\":\"FAILED\",\"error\":\"line 3: statement 'foo' is outside the strategy subset\","
                    + "\"warnings\":[],\"sourceText\":null,\"meta\":null}";
        } else {
            response = JSON.writeValueAsString(Map.of(
                    "status", "OK",
                    "sourceText", GENERATED,
                    "warnings", java.util.List.of(),
                    "error", "",
                    "meta", Map.of()));
        }
        byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("content-type", "application/json");
        exchange.sendResponseHeaders(200, bytes.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(bytes);
        }
    }

    private static String loadReferenceStrategy() {
        Path[] candidates = new Path[] {
            Path.of("runtime", "python", "tradepulse_runtime", "chart_scripts", "supertrend_special_patterns.py"),
            Path.of("..", "runtime", "python", "tradepulse_runtime", "chart_scripts", "supertrend_special_patterns.py"),
            Path.of("..", "..", "runtime", "python", "tradepulse_runtime", "chart_scripts", "supertrend_special_patterns.py")
        };
        for (Path candidate : candidates) {
            if (Files.exists(candidate)) {
                try {
                    return Files.readString(candidate, StandardCharsets.UTF_8);
                } catch (IOException ex) {
                    throw new IllegalStateException("cannot read reference strategy", ex);
                }
            }
        }
        throw new IllegalStateException("reference strategy not found");
    }

    private static String pineBody(String source) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "pine");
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
}
