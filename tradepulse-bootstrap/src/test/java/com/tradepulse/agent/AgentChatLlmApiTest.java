package com.tradepulse.agent;

import static org.assertj.core.api.Assertions.assertThat;
import static org.hamcrest.Matchers.containsString;
import static org.hamcrest.Matchers.not;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.UUID;

import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;
import okhttp3.mockwebserver.RecordedRequest;

@SpringBootTest
@AutoConfigureMockMvc
class AgentChatLlmApiTest {

    private static final String LLM_API_KEY = "sk-test-llm-key-do-not-leak";

    private static final MockWebServer llmServer = startLlm();

    @Autowired
    private MockMvc mockMvc;

    private static MockWebServer startLlm() {
        MockWebServer server = new MockWebServer();
        try {
            server.start();
        } catch (Exception ex) {
            throw new ExceptionInInitializerError(ex);
        }
        return server;
    }

    @AfterAll
    static void stopLlm() throws Exception {
        llmServer.shutdown();
    }

    @Test
    void chat_whenLlmConfigured_forwardsAndReturnsModelContent() throws Exception {
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody(
                                """
                                {"id":"chatcmpl-test","choices":[{"index":0,
                                 "message":{"role":"assistant","content":"LLM_REPLY_OK"}}]}
                                """));

        String token = registerWithLlmSettings();
        mockMvc.perform(
                        post("/api/v1/agent/chat/completions")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"model":"tradepulse-tools",
                                         "messages":[{"role":"user","content":"列出我的策略"}]}
                                        """))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.object").value("chat.completion"))
                .andExpect(jsonPath("$.choices[0].message.role").value("assistant"))
                .andExpect(jsonPath("$.choices[0].message.content").value("LLM_REPLY_OK"));

        RecordedRequest recorded = llmServer.takeRequest();
        assertThat(recorded.getMethod()).isEqualTo("POST");
        assertThat(recorded.getPath()).isEqualTo("/v1/chat/completions");
        assertThat(recorded.getHeader(HttpHeaders.AUTHORIZATION)).isEqualTo("Bearer " + LLM_API_KEY);
        String body = recorded.getBody().readUtf8();
        assertThat(body).contains("\"role\":\"system\"");
        assertThat(body).contains("\"role\":\"user\"");
        assertThat(body).contains("列出我的策略");
        assertThat(body).contains("gpt-4o-mini");
        assertThat(body).contains("\"tools\"");
        assertThat(body).contains("list_strategies");
        assertThat(body).contains("list_orders");
        assertThat(body).doesNotContain("apiSecret");
    }

    @Test
    void chat_whenLlmNon2xx_returnsUpstreamErrorWithoutLeakingKey() throws Exception {
        llmServer.enqueue(
                new MockResponse()
                        .setResponseCode(500)
                        .setHeader("Content-Type", "application/json")
                        .setBody("{\"error\":\"internal\",\"api_key\":\"" + LLM_API_KEY + "\"}"));

        String token = registerWithLlmSettings();
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/agent/chat/completions")
                                        .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content(
                                                """
                                                {"model":"tradepulse-tools",
                                                 "messages":[{"role":"user","content":"hello"}]}
                                                """))
                        .andExpect(status().isBadGateway())
                        .andExpect(jsonPath("$.code").value("UPSTREAM_ERROR"))
                        .andExpect(jsonPath("$.message").value(containsString("LLM")))
                        .andExpect(jsonPath("$.message").value(not(containsString(LLM_API_KEY))))
                        .andReturn();

        assertThat(result.getResponse().getContentAsString()).doesNotContain(LLM_API_KEY);
        llmServer.takeRequest();
    }

    private String registerWithLlmSettings() throws Exception {
        String email = "agent-llm-" + UUID.randomUUID() + "@tradepulse.test";
        MvcResult result =
                mockMvc.perform(
                                post("/api/v1/auth/register")
                                        .contentType(MediaType.APPLICATION_JSON)
                                        .content("{\"email\":\"" + email + "\",\"password\":\"secret1\"}"))
                        .andExpect(status().isCreated())
                        .andReturn();
        String token = jsonField(result, "accessToken");
        mockMvc.perform(
                        put("/api/v1/agent/settings")
                                .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                                .contentType(MediaType.APPLICATION_JSON)
                                .content(
                                        """
                                        {"enabled":true,
                                         "baseUrl":"%s",
                                         "apiKey":"%s",
                                         "model":"gpt-4o-mini",
                                         "path":"/v1/chat/completions"}
                                        """
                                                .formatted(llmBaseUrl(), LLM_API_KEY)))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.apiKeySet").value(true));
        return token;
    }

    private static String llmBaseUrl() {
        return llmServer.url("/").url().toString().replaceAll("/$", "");
    }

    private static String jsonField(MvcResult result, String field) throws Exception {
        String json = result.getResponse().getContentAsString();
        String needle = "\"" + field + "\":\"";
        int start = json.indexOf(needle);
        if (start < 0) {
            throw new IllegalStateException("Field not found: " + field + " in " + json);
        }
        start += needle.length();
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }
}
