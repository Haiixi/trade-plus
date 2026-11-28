package com.tradepulse.chart;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import tools.jackson.databind.JsonNode;

/**
 * AC-05 私有产物数量上限：每个用户最多 N 个产物（本测试把它压到 1）。
 * 缓存命中的编译不占新额度；删掉产物后可以再编译新的。
 */
@SpringBootTest(properties = {
        "tradepulse.python-runtime.base-url=http://127.0.0.1:59999",
        "tradepulse.chart-studies.max-artifacts-per-user=1",
        "tradepulse.marketdata.candle-notify-listener.enabled=false"})
@AutoConfigureMockMvc
class ChartStudiesArtifactLimitApiTest extends ChartWsTestSupport {

    private static final String SEED_EMAIL = "guojiawei@tradepulse.local";
    private static final String SEED_PASSWORD = "123456";

    @Autowired
    private MockMvc mockMvc;

    @Test
    void artifactPerUserLimit_429OnNewArtifact_butCacheHitsAndPostDeleteCompileStillWork() throws Exception {
        // 用全新用户：额度是「该用户已有产物数」，不能受同库其他测试的产物影响
        String token = registerAndLogin();
        String first = compile(token, REFERENCE_SOURCE);
        // 同一源码再编译：命中缓存 → 200，不占新额度
        MvcResult cached = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(REFERENCE_SOURCE)))
                .andExpect(status().isOk())
                .andReturn();
        assertThat(JSON.readTree(cached.getResponse().getContentAsString()).path("artifactId").asString())
                .isEqualTo(first);

        // 不同源码 + 已到上限 → 429 RATE_LIMITED（retryable）
        MvcResult rejected = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(REFERENCE_SOURCE + "\n# over limit\n")))
                .andExpect(status().isTooManyRequests())
                .andReturn();
        JsonNode body = JSON.readTree(rejected.getResponse().getContentAsString());
        assertThat(body.path("code").asString()).isEqualTo("RATE_LIMITED");
        assertThat(body.path("retryable").asBoolean()).isTrue();

        // 删掉第一个产物后再编译 → 重新可用
        mockMvc.perform(delete("/api/v1/chart-studies/artifacts/" + first)
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token))
                .andExpect(status().isOk());
        String second = compile(token, REFERENCE_SOURCE + "\n# after delete\n");
        assertThat(second).isNotEqualTo(first);
    }

    private String compile(String token, String source) throws Exception {
        MvcResult result = mockMvc.perform(post("/api/v1/chart-studies/compile")
                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content(compileBody(source)))
                .andExpect(status().isCreated())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("artifactId").asString();
    }

    private static String compileBody(String sourceText) {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("schemaVersion", 2);
        body.put("studyKind", "strategy");
        body.put("language", "python");
        body.put("sourceText", sourceText);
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

    /** 每次用新用户，保证产物额度从 0 开始。 */
    private String registerAndLogin() throws Exception {
        String email = "artifact-limit-" + UUID.randomUUID().toString().substring(0, 8) + "@test.local";
        mockMvc.perform(post("/api/v1/auth/register")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email
                                + "\",\"password\":\"secret123\",\"displayName\":\"limit\"}"))
                .andExpect(status().is2xxSuccessful());
        MvcResult result = mockMvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"email\":\"" + email + "\",\"password\":\"secret123\"}"))
                .andExpect(status().isOk())
                .andReturn();
        return JSON.readTree(result.getResponse().getContentAsString()).path("accessToken").asString();
    }
}
